/* === N0ctOS Setup ===
 *
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include "N0ctOSSettingsViewStep.h"

#include "CppJob.h"
#include "GlobalStorage.h"
#include "JobQueue.h"
#include "Settings.h"
#include "utils/Logger.h"
#include "utils/System.h"
#include "utils/Variant.h"

#include <QApplication>
#include <QDir>
#include <QFile>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QMessageBox>
#include <QProcess>
#include <QPushButton>
#include <QRegularExpression>
#include <QStandardPaths>
#include <QTimer>
#include <QUuid>
#include <QCoreApplication>

#include <algorithm>
#include <functional>
#include <memory>
#include <chrono>

namespace
{
QString
humanize(const QString& identifier)
{
    QString value = identifier;
    value.replace(QLatin1Char('_'), QLatin1Char(' '));
    value.replace(QLatin1Char('-'), QLatin1Char(' '));
    if (!value.isEmpty())
    {
        value[0] = value.at(0).toUpper();
    }
    return value;
}

QStringList
jsonStringList(const QJsonValue& value)
{
    QStringList result;
    for (const QJsonValue& item : value.toArray())
    {
        if (item.isString() && !item.toString().isEmpty())
        {
            result.append(item.toString());
        }
    }
    return result;
}

class N0ctOSSettingsApplyJob final : public Calamares::Job
{
public:
    N0ctOSSettingsApplyJob(
        const QString& executable,
        const QJsonObject& settingsTemplate,
        bool installTarget)
        : m_executable(executable)
        , m_template(settingsTemplate)
        , m_installTarget(installTarget)
    {
    }

    QString prettyName() const override
    {
        return QObject::tr("Apply N0ctOS system settings");
    }

    QString prettyDescription() const override
    {
        return QObject::tr(
            "Apply the selected N0ctOS component options and save the shared system configuration.");
    }

    Calamares::JobResult exec() override
    {
        Calamares::System* system = Calamares::System::instance();
        const QString temporaryPath = QStringLiteral("/tmp/n0ct-setup-settings-%1.json")
            .arg(QUuid::createUuid().toString(QUuid::WithoutBraces));
        const QByteArray payload = QJsonDocument(m_template).toJson(QJsonDocument::Indented);

        if (!system->createTargetParentDirs(temporaryPath))
        {
            return Calamares::JobResult::error(
                QObject::tr("Could not prepare the N0ctOS settings template."),
                QObject::tr("Failed to create the temporary directory in the target system."));
        }

        const auto created = system->createTargetFile(
            temporaryPath, payload, Calamares::System::WriteMode::Overwrite);
        if (!created)
        {
            return Calamares::JobResult::error(
                QObject::tr("Could not write the N0ctOS settings template."),
                QObject::tr("The target system refused the temporary settings file."));
        }

        // The installer runs the backend as root inside the target system.
        // Do not let a PKEXEC_UID/SUDO_UID inherited from the live ISO cause
        // the target's authorization layer to resolve a *live* account UID
        // against the newly installed system's passwd/group database.
        // Modify mode intentionally retains those markers so the backend can
        // enforce the administrator-vs-self preference boundary.
        QStringList command;
        if (m_installTarget)
        {
            command = {
                QStringLiteral("env"),
                QStringLiteral("-u"), QStringLiteral("PKEXEC_UID"),
                QStringLiteral("-u"), QStringLiteral("SUDO_UID"),
                m_executable,
                QStringLiteral("apply"),
                temporaryPath,
                QStringLiteral("--target-system")
            };
        }
        else
        {
            command = {m_executable, QStringLiteral("apply"), temporaryPath};
        }
        const auto result = system->targetEnvCommand(
            command, QString(), QString(), std::chrono::seconds(600));
        system->removeTargetFile(temporaryPath);

        if (result.getExitCode() != 0)
        {
            return result.explainProcess(command, std::chrono::seconds(600));
        }
        return Calamares::JobResult::ok();
    }

private:
    QString m_executable;
    QJsonObject m_template;
    bool m_installTarget = false;
};
} // namespace

N0ctOSSettingsViewStep::N0ctOSSettingsViewStep(QObject* parent)
    : Calamares::QmlViewStep(parent)
{
    m_setupExecutable = QStandardPaths::findExecutable(QStringLiteral("n0ct-setup"));
    if (m_setupExecutable.isEmpty())
    {
        m_setupExecutable = QStringLiteral("/usr/bin/n0ct-setup");
    }

    const auto* settings = Calamares::Settings::instance();
    m_mode = settings && settings->isSetupMode()
        ? QStringLiteral("modify")
        : QStringLiteral("install");

    // Refresh the power inventory while the power page is alive. The timer
    // updates telemetry only; it never resets pending user settings.
    m_powerRefreshTimer = new QTimer(this);
    m_powerRefreshTimer->setInterval(5000);
    connect(m_powerRefreshTimer, &QTimer::timeout, this, [this]()
    {
        if (m_pageId != QStringLiteral("power") || !m_ready || m_applying || m_powerRefreshInFlight)
        {
            return;
        }

        m_powerRefreshInFlight = true;
        runJsonCommandAsync(
            {QStringLiteral("detect"), QStringLiteral("power"), QStringLiteral("--json")},
            [this](bool success, QJsonObject inventory, const QString& error)
            {
                m_powerRefreshInFlight = false;
                if (!success)
                {
                    cWarning() << "N0ctOS live power refresh failed:" << error;
                    return;
                }

                m_powerCapabilities = inventory.toVariantMap();
                m_powerBatteries = inventory.value(QStringLiteral("batteries")).toArray().toVariantList();

                // In Modify mode the live system is authoritative. Adopt profile
                // changes made by other controllers (for example Quickshell), but
                // never overwrite a profile the user is currently editing here.
                if (m_mode == QStringLiteral("modify") && !m_powerProfileEdited)
                {
                    const QStringList profiles = jsonStringList(inventory.value(QStringLiteral("profiles")));
                    const QString current = inventory.value(QStringLiteral("current_profile")).toString();
                    if (profiles.contains(current))
                    {
                        m_powerSettings.insert(QStringLiteral("profile"), current);
                        m_originalPowerSettings.insert(QStringLiteral("profile"), current);
                    }
                }

                emit inventoryChanged();
                emit settingsChanged();
            });
    });
}

void
N0ctOSSettingsViewStep::onActivate()
{
    if (m_pageId == QStringLiteral("swap"))
    {
        syncZramGlobalStorage();
    }

    if (m_pageId == QStringLiteral("advanced"))
    {
        if (auto* queue = Calamares::JobQueue::instance())
        {
            if (auto* storage = queue->globalStorage())
            {
                const QString storedMode = storage->value(QStringLiteral("n0ctos.hardwareMode")).toString();
                if ((storedMode == QStringLiteral("auto") || storedMode == QStringLiteral("manual"))
                    && storedMode != m_hardwareMode)
                {
                    m_hardwareMode = storedMode;
                    emit settingsChanged();
                }
            }
        }
    }

    Calamares::QmlViewStep::onActivate();
}

QString
N0ctOSSettingsViewStep::pageTitle() const
{
    if (m_pageId == QStringLiteral("accounts")) return tr("Accounts");
    if (m_pageId == QStringLiteral("drivers")) return tr("Drivers");
    if (m_pageId == QStringLiteral("updates")) return tr("Updates");
    if (m_pageId == QStringLiteral("environments")) return tr("Software");
    if (m_pageId == QStringLiteral("power")) return tr("Power");
    if (m_pageId == QStringLiteral("sessions")) return tr("Sessions");
    if (m_pageId == QStringLiteral("swap")) return tr("Memory & Swap");
    return tr("Advanced");
}

QString
N0ctOSSettingsViewStep::pageSubtitle() const
{
    if (m_pageId == QStringLiteral("accounts")) return tr("Create, update and manage local user accounts.");
    if (m_pageId == QStringLiteral("drivers")) return tr("Inspect hardware, select CPU and GPU drivers, and review driver updates.");
    if (m_pageId == QStringLiteral("updates")) return tr("Choose a reviewed automatic update policy for this system.");
    if (m_pageId == QStringLiteral("environments")) return tr("Browse software collections and select individual apps, runtimes, tools and game components.");
    if (m_pageId == QStringLiteral("power")) return tr("Choose a power profile and configure battery-aware behaviour.");
    if (m_pageId == QStringLiteral("sessions")) return tr("Manage desktop sessions, login greeters and the default session.");
    if (m_pageId == QStringLiteral("swap")) return tr("Configure ZRAM and swap behaviour for this system.");
    return tr("Manage kernels, security policies and system services.");
}

QString
N0ctOSSettingsViewStep::pageIcon() const
{
    if (m_pageId == QStringLiteral("accounts")) return QStringLiteral("♙");
    if (m_pageId == QStringLiteral("drivers")) return QStringLiteral("◈");
    if (m_pageId == QStringLiteral("updates")) return QStringLiteral("↻");
    if (m_pageId == QStringLiteral("environments")) return QStringLiteral("◩");
    if (m_pageId == QStringLiteral("power")) return QStringLiteral("⏻");
    if (m_pageId == QStringLiteral("sessions")) return QStringLiteral("▣");
    if (m_pageId == QStringLiteral("swap")) return QStringLiteral("▤");
    return QStringLiteral("⚙");
}

QString
N0ctOSSettingsViewStep::prettyName() const
{
    return pageTitle();
}

QString
N0ctOSSettingsViewStep::prettyStatus() const
{
    if (!m_ready)
    {
        return {};
    }

    QStringList changes;
    const auto appendSelectionDiff = [&changes](
        const QString& label,
        const QStringList& before,
        const QStringList& after)
    {
        for (const QString& item : after)
        {
            if (!before.contains(item))
            {
                changes.append(tr("%1: add %2.")
                    .arg(label.toHtmlEscaped(), humanize(item).toHtmlEscaped()));
            }
        }
        for (const QString& item : before)
        {
            if (!after.contains(item))
            {
                changes.append(tr("%1: remove %2.")
                    .arg(label.toHtmlEscaped(), humanize(item).toHtmlEscaped()));
            }
        }
    };

    if (m_pageId == QStringLiteral("drivers"))
    {
        if (m_mode != QStringLiteral("install"))
        {
            return {};
        }
        for (auto it = m_driverSelections.cbegin(); it != m_driverSelections.cend(); ++it)
        {
            QString profileLabel = it.value().toString();
            QString deviceLabel = it.key();
            for (const QVariant& cardValue : m_hardwareCards)
            {
                const QVariantMap card = cardValue.toMap();
                if (card.value(QStringLiteral("id")).toString() != it.key())
                {
                    continue;
                }
                deviceLabel = card.value(QStringLiteral("vendor")).toString()
                    + QStringLiteral(" ")
                    + card.value(QStringLiteral("product")).toString();
                for (const QVariant& optionValue : card.value(QStringLiteral("options")).toList())
                {
                    const QVariantMap option = optionValue.toMap();
                    if (option.value(QStringLiteral("id")).toString() == profileLabel)
                    {
                        profileLabel = option.value(QStringLiteral("label")).toString();
                        break;
                    }
                }
                break;
            }
            changes.append(tr("%1: %2.")
                .arg(deviceLabel.toHtmlEscaped(),
                     (profileLabel == QStringLiteral("disabled")
                          ? tr("disable driver packages")
                          : profileLabel).toHtmlEscaped()));
        }
        return changes.join(QStringLiteral("<br/>"));
    }

    if (m_pageId == QStringLiteral("environments"))
    {
        const QStringList before = m_mode == QStringLiteral("install") && m_environmentApplyRequested
            ? m_initialEnvironmentSelections
            : m_originalSelections.value(QStringLiteral("environments"));
        const QStringList after = m_mode == QStringLiteral("install") && m_environmentApplyRequested
            ? m_environmentQueuedSelections
            : m_selectedSelections.value(QStringLiteral("environments"));
        appendSelectionDiff(tr("Environments"), before, after);
        if (m_mode == QStringLiteral("install") && m_environmentApplyRequested
            && m_queuedEnvironmentSettings != m_originalEnvironmentSettings)
        {
            changes.append(tr("Apply the selected environment configuration."));
        }
        return changes.join(QStringLiteral("<br/>"));
    }

    if (m_pageId == QStringLiteral("updates"))
    {
        appendSelectionDiff(
            tr("Automatic updates"),
            m_originalSelections.value(QStringLiteral("automatic_updates")),
            m_selectedSelections.value(QStringLiteral("automatic_updates")));
        return changes.join(QStringLiteral("<br/>"));
    }

    if (m_pageId == QStringLiteral("power"))
    {
        if (m_mode == QStringLiteral("install") && m_powerApplyRequested)
        {
            const QJsonObject system = m_powerQueuedTemplate.value(QStringLiteral("system")).toObject();
            const QJsonObject power = system.value(QStringLiteral("settings")).toObject()
                .value(QStringLiteral("power")).toObject();
            const QString profile = power.value(QStringLiteral("profile")).toString();
            if (!profile.isEmpty())
            {
                changes.append(tr("Set power profile to %1.")
                    .arg(humanize(profile).toHtmlEscaped()));
            }
            if (power.contains(QStringLiteral("battery_ranges"))
                || power.contains(QStringLiteral("battery_conservation"))
                || power.contains(QStringLiteral("cpu")))
            {
                changes.append(tr("Apply the selected battery and CPU power settings."));
            }
        }
        else if (powerHasChanges())
        {
            const QString before = m_originalPowerSettings.value(QStringLiteral("profile")).toString();
            const QString after = m_powerSettings.value(QStringLiteral("profile")).toString();
            if (before != after && !after.isEmpty())
            {
                changes.append(tr("Change power profile from %1 to %2.")
                    .arg(humanize(before).toHtmlEscaped(), humanize(after).toHtmlEscaped()));
            }
            if (m_originalPowerSettings.value(QStringLiteral("battery_ranges"))
                    != m_powerSettings.value(QStringLiteral("battery_ranges"))
                || m_originalPowerSettings.value(QStringLiteral("battery_conservation"))
                    != m_powerSettings.value(QStringLiteral("battery_conservation"))
                || m_originalPowerSettings.value(QStringLiteral("cpu"))
                    != m_powerSettings.value(QStringLiteral("cpu")))
            {
                changes.append(tr("Update battery and CPU power settings."));
            }
        }
        return changes.join(QStringLiteral("<br/>"));
    }

    if (m_pageId == QStringLiteral("sessions"))
    {
        const QStringList domains{
            QStringLiteral("window_managers"),
            QStringLiteral("desktop_environments"),
            QStringLiteral("greeters")
        };
        for (const QString& domain : domains)
        {
            const QStringList after = m_mode == QStringLiteral("install") && m_sessionsApplyRequested
                ? m_sessionsQueuedSelections.value(domain)
                : m_selectedSelections.value(domain);
            appendSelectionDiff(humanize(domain), m_originalSelections.value(domain), after);
        }

        const QString queuedGreeter = m_mode == QStringLiteral("install") && m_sessionsApplyRequested
            ? m_queuedDefaultGreeter
            : m_defaultGreeter;
        if (queuedGreeter != m_originalDefaultGreeter)
        {
            changes.append(queuedGreeter.isEmpty()
                ? tr("Clear the default login greeter.")
                : tr("Set %1 as the default login greeter.")
                    .arg(humanize(queuedGreeter).toHtmlEscaped()));
        }
        return changes.join(QStringLiteral("<br/>"));
    }

    if (m_pageId == QStringLiteral("swap"))
    {
        const bool queuedInstall = m_mode == QStringLiteral("install") && m_zramApplyRequested;
        const QStringList before = m_originalSelections.value(QStringLiteral("zram"));
        const QStringList after = queuedInstall
            ? jsonStringList(m_zramQueuedTemplate.value(QStringLiteral("system")).toObject()
                  .value(QStringLiteral("add")).toObject().value(QStringLiteral("zram")))
            : m_selectedSelections.value(QStringLiteral("zram"));
        appendSelectionDiff(tr("ZRAM"), before, after);
        if (queuedInstall)
        {
            changes.append(tr("Configure ZRAM with the %1 preset.")
                .arg(humanize(m_zramSettings.value(QStringLiteral("preset")).toString()).toHtmlEscaped()));
        }
        else if (m_zramSettings != m_originalZramSettings)
        {
            changes.append(tr("Update ZRAM size, compression or swap-priority settings."));
        }
        return changes.join(QStringLiteral("<br/>"));
    }

    if (m_pageId != QStringLiteral("advanced"))
    {
        return {};
    }

    for (const QVariant& domainValue : m_domainRows)
    {
        const QVariantMap domain = domainValue.toMap();
        const QString domainId = domain.value(QStringLiteral("id")).toString();
        if (domainId == QStringLiteral("environments")
            || domainId == QStringLiteral("automatic_updates")
            || domainId == QStringLiteral("zram")
            || domainId == QStringLiteral("window_managers")
            || domainId == QStringLiteral("desktop_environments")
            || domainId == QStringLiteral("greeters"))
        {
            continue;
        }
        appendSelectionDiff(
            domain.value(QStringLiteral("label")).toString(),
            m_originalSelections.value(domainId),
            m_selectedSelections.value(domainId));
    }

    if (m_mode == QStringLiteral("install") || m_kernelInventoryLoaded)
    {
        QStringList kernelAdds;
        QStringList kernelRemoves;
        for (const QString& kernel : m_selectedKernels)
        {
            if (!m_installedKernels.contains(kernel))
            {
                kernelAdds.append(humanize(kernel));
            }
        }
        for (const QString& kernel : m_installedKernels)
        {
            if (!m_selectedKernels.contains(kernel))
            {
                kernelRemoves.append(humanize(kernel));
            }
        }
        if (!kernelAdds.isEmpty())
        {
            changes.append(tr("Install kernel profiles: %1.")
                .arg(kernelAdds.join(QStringLiteral(", ")).toHtmlEscaped()));
        }
        if (!kernelRemoves.isEmpty())
        {
            changes.append(tr("Remove kernel profiles: %1.")
                .arg(kernelRemoves.join(QStringLiteral(", ")).toHtmlEscaped()));
        }

        QStringList headerAdds;
        QStringList headerRemoves;
        for (const QString& kernel : m_selectedHeaders)
        {
            if (!m_installedHeaders.contains(kernel))
            {
                headerAdds.append(humanize(kernel));
            }
        }
        for (const QString& kernel : m_installedHeaders)
        {
            if (!m_selectedHeaders.contains(kernel))
            {
                headerRemoves.append(humanize(kernel));
            }
        }
        if (!headerAdds.isEmpty())
        {
            changes.append(tr("Install kernel headers: %1.")
                .arg(headerAdds.join(QStringLiteral(", ")).toHtmlEscaped()));
        }
        if (!headerRemoves.isEmpty())
        {
            changes.append(tr("Remove kernel headers: %1.")
                .arg(headerRemoves.join(QStringLiteral(", ")).toHtmlEscaped()));
        }
    }

    return changes.join(QStringLiteral("<br/>"));
}

bool
N0ctOSSettingsViewStep::isNextEnabled() const
{
    return m_ready
        && !m_applying
        && (m_pageId != QStringLiteral("environments") || environmentPendingCount() == 0)
        && (m_pageId != QStringLiteral("power") || !powerHasChanges())
        && (m_pageId != QStringLiteral("sessions") || !sessionHasChanges())
        && (m_pageId != QStringLiteral("swap") || !zramHasChanges());
}

bool
N0ctOSSettingsViewStep::shouldValidateBeforeExecution() const
{
    // Settings pages are optional and can be intentionally skipped from the sidebar.
    return false;
}

bool
N0ctOSSettingsViewStep::isBackEnabled() const
{
    return !m_applying;
}

bool
N0ctOSSettingsViewStep::isAtBeginning() const
{
    return true;
}

bool
N0ctOSSettingsViewStep::isAtEnd() const
{
    return true;
}

Calamares::JobList
N0ctOSSettingsViewStep::jobs() const
{
    if (!m_ready)
    {
        return {};
    }

    if (m_pageId == QStringLiteral("advanced"))
    {
        return {Calamares::job_ptr(new N0ctOSSettingsApplyJob(
            m_setupExecutable, buildTemplate(), m_mode == QStringLiteral("install")))};
    }

    if (m_pageId == QStringLiteral("environments")
        && m_mode == QStringLiteral("install")
        && m_environmentApplyRequested
        && !m_environmentJobCreated)
    {
        m_environmentJobCreated = true;
        return {Calamares::job_ptr(new N0ctOSSettingsApplyJob(
            m_setupExecutable, m_environmentQueuedTemplate, true))};
    }

    if (m_pageId == QStringLiteral("power")
        && m_mode == QStringLiteral("install")
        && m_powerApplyRequested
        && !m_powerJobCreated)
    {
        m_powerJobCreated = true;
        return {Calamares::job_ptr(new N0ctOSSettingsApplyJob(
            m_setupExecutable, m_powerQueuedTemplate, true))};
    }

    if (m_pageId == QStringLiteral("sessions")
        && m_mode == QStringLiteral("install")
        && m_sessionsApplyRequested
        && !m_sessionsJobCreated)
    {
        m_sessionsJobCreated = true;
        return {Calamares::job_ptr(new N0ctOSSettingsApplyJob(
            m_setupExecutable, m_sessionsQueuedTemplate, true))};
    }

    if (m_pageId == QStringLiteral("swap")
        && m_mode == QStringLiteral("install")
        && m_zramApplyRequested
        && !m_zramJobCreated)
    {
        m_zramJobCreated = true;
        return {Calamares::job_ptr(new N0ctOSSettingsApplyJob(
            m_setupExecutable, m_zramQueuedTemplate, true))};
    }

    if (m_pageId == QStringLiteral("updates"))
    {
        const QJsonObject settingsTemplate = buildTemplate();
        const QJsonObject system = settingsTemplate.value(QStringLiteral("system")).toObject();
        if (!system.value(QStringLiteral("add")).toObject().isEmpty()
            || !system.value(QStringLiteral("remove")).toObject().isEmpty())
        {
            return {Calamares::job_ptr(new N0ctOSSettingsApplyJob(
                m_setupExecutable, settingsTemplate, m_mode == QStringLiteral("install")))};
        }
    }
    return {};
}

void
N0ctOSSettingsViewStep::setConfigurationMap(const QVariantMap& configurationMap)
{
    const QString configuredExecutable = Calamares::getString(
        configurationMap, QStringLiteral("setupExecutable"));
    if (!configuredExecutable.isEmpty())
    {
        m_setupExecutable = configuredExecutable;
    }

    m_pageId = moduleInstanceKey().id();
    if (m_pageId == QStringLiteral("n0ctossettings") || m_pageId.isEmpty())
    {
        m_pageId = QStringLiteral("advanced");
    }
    emit pageChanged();

    // Let Calamares create the shared QML component before inspecting hardware
    // or starting the Python backend. Doing detection synchronously here keeps
    // the QmlViewStep waiting widget on screen and can block every settings page.
    Calamares::QmlViewStep::setConfigurationMap(configurationMap);

    QTimer::singleShot(0, this, [this]()
    {
        loadPageData();
    });
}


void
N0ctOSSettingsViewStep::runJsonCommandAsync(
    const QStringList& arguments,
    JsonCallback callback)
{
    const quint64 generation = m_loadGeneration;
    auto completed = std::make_shared<bool>(false);
    auto* process = new QProcess(this);
    auto* timeout = new QTimer(process);
    timeout->setSingleShot(true);

    m_loadProcess = process;
    process->setProgram(m_setupExecutable);
    process->setArguments(arguments);

    connect(timeout, &QTimer::timeout, process,
            [this, process, callback, completed, generation]()
    {
        if (*completed || generation != m_loadGeneration)
        {
            return;
        }

        *completed = true;
        if (m_loadProcess == process)
        {
            m_loadProcess = nullptr;
        }
        process->kill();
        callback(
            false,
            QJsonObject{},
            tr("n0ct-setup timed out while loading page data."));
    });

    connect(process, &QProcess::finished, this,
            [this, process, timeout, callback, completed, generation](
                int exitCode, QProcess::ExitStatus exitStatus)
    {
        timeout->stop();

        const QByteArray standardOutput = process->readAllStandardOutput();
        const QString standardError = QString::fromLocal8Bit(
            process->readAllStandardError()).trimmed();

        if (m_loadProcess == process)
        {
            m_loadProcess = nullptr;
        }

        if (!*completed && generation == m_loadGeneration)
        {
            *completed = true;
            if (exitStatus != QProcess::NormalExit || exitCode != 0)
            {
                callback(
                    false,
                    QJsonObject{},
                    standardError.isEmpty()
                        ? tr("n0ct-setup exited with status %1.").arg(exitCode)
                        : standardError);
            }
            else
            {
                QJsonParseError parseError;
                const QJsonDocument document = QJsonDocument::fromJson(
                    standardOutput, &parseError);
                if (parseError.error != QJsonParseError::NoError || !document.isObject())
                {
                    callback(
                        false,
                        QJsonObject{},
                        tr("n0ct-setup returned invalid JSON: %1").arg(parseError.errorString()));
                }
                else
                {
                    callback(true, document.object(), QString{});
                }
            }
        }

        process->deleteLater();
    });

    connect(process, &QProcess::errorOccurred, this,
            [this, process, timeout, callback, completed, generation](QProcess::ProcessError error)
    {
        if (error != QProcess::FailedToStart || *completed || generation != m_loadGeneration)
        {
            return;
        }

        *completed = true;
        timeout->stop();
        if (m_loadProcess == process)
        {
            m_loadProcess = nullptr;
        }
        callback(false, QJsonObject{}, process->errorString());
        process->deleteLater();
    });

    timeout->start(45000);
    process->start();
}

void
N0ctOSSettingsViewStep::loadPageData()
{
    ++m_loadGeneration;
    if (m_loadProcess)
    {
        m_loadProcess->kill();
        m_loadProcess->deleteLater();
        m_loadProcess = nullptr;
    }

    setErrorMessage(QString{});
    setStatus(tr("Loading page data…"), false);

    if (m_pageId == QStringLiteral("advanced")
        || m_pageId == QStringLiteral("updates")
        || m_pageId == QStringLiteral("environments")
        || m_pageId == QStringLiteral("sessions")
        || m_pageId == QStringLiteral("swap"))
    {
        loadBackendData();
    }
    else if (m_pageId == QStringLiteral("drivers"))
    {
        loadHardwareData();
    }
    else if (m_pageId == QStringLiteral("power"))
    {
        loadPowerData();
    }
    else
    {
        setStatus(tr("This settings page is ready."), true);
    }
}


void
N0ctOSSettingsViewStep::loadServices()
{
    if (m_pageId != QStringLiteral("advanced"))
    {
        return;
    }

    if (m_mode != QStringLiteral("modify"))
    {
        m_services.clear();
        m_selectedService.clear();
        m_serviceDetailLoading = false;
        emit servicesChanged();
        setStatus(tr("Service management becomes available after N0ctOS is installed and booted."), true);
        return;
    }

    setStatus(tr("Inspecting installed system services…"), false);
    runJsonCommandAsync(
        {QStringLiteral("services"), QStringLiteral("list"), QStringLiteral("--json")},
        [this](bool success, QJsonObject inventory, const QString& error)
        {
            if (!success)
            {
                m_services.clear();
                emit servicesChanged();
                setStatus(tr("Could not load system services: %1").arg(error), true);
                return;
            }

            m_services = inventory.value(QStringLiteral("services")).toArray().toVariantList();
            emit servicesChanged();
            setStatus(
                tr("Loaded %1 system service units. Select a service for low-level details and controls.")
                    .arg(inventory.value(QStringLiteral("count")).toInt(m_services.size())),
                true);
        });
}

void
N0ctOSSettingsViewStep::inspectService(const QString& unit)
{
    if (m_mode != QStringLiteral("modify") || unit.trimmed().isEmpty())
    {
        return;
    }

    m_selectedService = {
        {QStringLiteral("unit"), unit},
        {QStringLiteral("loading"), true}
    };
    m_serviceDetailLoading = true;
    emit servicesChanged();

    runJsonCommandAsync(
        {QStringLiteral("services"), QStringLiteral("show"), unit, QStringLiteral("--json")},
        [this, unit](bool success, QJsonObject detail, const QString& error)
        {
            m_serviceDetailLoading = false;
            if (!success)
            {
                m_selectedService = {
                    {QStringLiteral("unit"), unit},
                    {QStringLiteral("error"), error}
                };
                setStatus(tr("Could not inspect %1: %2").arg(unit, error), true);
            }
            else
            {
                m_selectedService = detail.toVariantMap();
            }
            emit servicesChanged();
        });
}

bool
N0ctOSSettingsViewStep::applyServiceAction(const QString& unit, const QString& action)
{
    static const QStringList allowedActions{
        QStringLiteral("enable"),
        QStringLiteral("disable"),
        QStringLiteral("start"),
        QStringLiteral("stop"),
        QStringLiteral("restart")
    };
    if (m_mode != QStringLiteral("modify")
        || m_serviceActionRunning
        || unit.trimmed().isEmpty()
        || !allowedActions.contains(action))
    {
        return false;
    }

    m_serviceActionRunning = true;
    emit statusChanged();
    setStatus(tr("%1 %2…").arg(action.left(1).toUpper() + action.mid(1), unit), false);

    runJsonCommandAsync(
        {QStringLiteral("services"), QStringLiteral("action"), unit, action, QStringLiteral("--json")},
        [this, unit, action](bool success, QJsonObject result, const QString& error)
        {
            m_serviceActionRunning = false;
            emit statusChanged();
            if (!success)
            {
                setStatus(tr("Could not %1 %2: %3").arg(action, unit, error), true);
                return;
            }

            m_selectedService = result.value(QStringLiteral("service")).toObject().toVariantMap();
            emit servicesChanged();
            runJsonCommandAsync(
                {QStringLiteral("services"), QStringLiteral("list"), QStringLiteral("--json")},
                [this, action, unit](bool listed, QJsonObject inventory, const QString& inventoryError)
                {
                    if (listed)
                    {
                        m_services = inventory.value(QStringLiteral("services")).toArray().toVariantList();
                        emit servicesChanged();
                    }
                    else
                    {
                        cWarning() << "Service action succeeded but the refreshed inventory failed:"
                                   << inventoryError;
                    }
                    setStatus(tr("%1 %2 successfully.")
                                  .arg(action.left(1).toUpper() + action.mid(1), unit), true);
                });
        });
    return true;
}

void
N0ctOSSettingsViewStep::loadHardwareData()
{
    setStatus(tr("Inspecting CPU and PCI hardware…"), false);

    const auto detectHardware = [this]()
    {
        runJsonCommandAsync(
            {QStringLiteral("detect"), QStringLiteral("hardware"), QStringLiteral("--mode"), m_mode, QStringLiteral("--json")},
            [this](bool success, QJsonObject hardware, const QString& error)
            {
                if (!success)
                {
                    setStatus(tr("Hardware detection failed: %1").arg(error), true);
                    cWarning() << "N0ctOS hardware detection failed:" << error;
                    return;
                }

                loadHardware(hardware);
                setStatus(
                    tr("Hardware and compatible driver options are ready."),
                    true);
            });
    };

    if (m_mode != QStringLiteral("modify"))
    {
        detectHardware();
        return;
    }

    runJsonCommandAsync(
        {QStringLiteral("status"), QStringLiteral("--json")},
        [this, detectHardware](bool success, QJsonObject status, const QString& error)
        {
            if (!success)
            {
                setStatus(tr("Could not read the existing driver policy: %1").arg(error), true);
                cWarning() << "Could not read existing N0ctOS driver policy:" << error;
                return;
            }

            loadInstalledState(status);
            detectHardware();
        });
}


void
N0ctOSSettingsViewStep::loadPowerData()
{
    setStatus(tr("Detecting batteries, CPU policies and available power profiles…"), false);

    const auto finishWithStatus = [this](const QJsonObject& inventory)
    {
        m_powerCapabilities = inventory.toVariantMap();
        m_powerBatteries = inventory.value(QStringLiteral("batteries")).toArray().toVariantList();

        const QStringList profiles = jsonStringList(inventory.value(QStringLiteral("profiles")));
        const QString current = inventory.value(QStringLiteral("current_profile")).toString();
        QString selectedProfile = m_powerSettings.value(QStringLiteral("profile")).toString();

        // In Modify mode show and track the actual active system profile rather
        // than a stale value from system.json. Fresh installs retain their
        // target selection semantics and use the live profile only as a default.
        if (m_mode == QStringLiteral("modify") && profiles.contains(current))
        {
            selectedProfile = current;
        }
        else if (selectedProfile.isEmpty())
        {
            if (profiles.contains(current))
            {
                selectedProfile = current;
            }
            else if (profiles.contains(QStringLiteral("balanced")))
            {
                selectedProfile = QStringLiteral("balanced");
            }
            else if (!profiles.isEmpty())
            {
                selectedProfile = profiles.first();
            }
        }
        if (!selectedProfile.isEmpty())
        {
            m_powerSettings.insert(QStringLiteral("profile"), selectedProfile);
        }
        m_powerProfileEdited = false;
        m_originalPowerSettings = m_powerSettings;

        emit inventoryChanged();
        emit settingsChanged();
        if (m_powerRefreshTimer && !m_powerRefreshTimer->isActive())
        {
            m_powerRefreshTimer->start();
        }

        if (m_powerBatteries.isEmpty()
            && !m_powerCapabilities.value(QStringLiteral("cpu")).toMap()
                    .value(QStringLiteral("available")).toBool())
        {
            setStatus(tr("No battery or CPU frequency controls were exposed by this hardware."), true);
        }
        else if (!m_powerCapabilities.value(QStringLiteral("conflicts")).toList().isEmpty())
        {
            setStatus(
                tr("Power hardware was detected, but another power manager is active. "
                   "Disable the conflicting manager before applying N0ctOS controls."),
                true);
        }
        else
        {
            setStatus(
                tr("Power hardware inventory is ready. Review profiles and supported battery limits, then Apply."),
                true);
        }
    };

    runJsonCommandAsync(
        {QStringLiteral("detect"), QStringLiteral("power"), QStringLiteral("--json")},
        [this, finishWithStatus](bool success, QJsonObject inventory, const QString& error)
        {
            if (!success)
            {
                setStatus(tr("Could not inspect power hardware: %1").arg(error), true);
                cWarning() << "N0ctOS power detection failed:" << error;
                return;
            }

            if (m_mode != QStringLiteral("modify"))
            {
                finishWithStatus(inventory);
                return;
            }

            runJsonCommandAsync(
                {QStringLiteral("status"), QStringLiteral("--json")},
                [this, inventory, finishWithStatus](bool statusOk, QJsonObject status, const QString& statusError)
                {
                    if (!statusOk)
                    {
                        setStatus(tr("Could not load saved power settings: %1").arg(statusError), true);
                        cWarning() << "Could not load saved N0ctOS power settings:" << statusError;
                        return;
                    }

                    loadInstalledState(status);
                    finishWithStatus(inventory);
                });
        });
}


void
N0ctOSSettingsViewStep::syncZramGlobalStorage()
{
    if (m_mode != QStringLiteral("install")
        || m_pageId != QStringLiteral("swap")
        || !m_selectedSelections.contains(QStringLiteral("zram")))
    {
        return;
    }

    auto* queue = Calamares::JobQueue::instance();
    auto* storage = queue ? queue->globalStorage() : nullptr;
    if (!storage)
    {
        return;
    }

    const QString initializedKey = QStringLiteral("n0ctos.zram.initialized");
    if (storage->value(initializedKey).toBool())
    {
        QStringList selected;
        if (storage->value(QStringLiteral("n0ctos.zram.enabled")).toBool())
        {
            selected.append(QStringLiteral("enabled"));
        }
        m_selectedSelections.insert(QStringLiteral("zram"), selected);

        const QVariantMap storedSettings = storage->value(
            QStringLiteral("n0ctos.zram.settings")).toMap();
        if (!storedSettings.isEmpty())
        {
            m_zramSettings = storedSettings;
        }
    }
    else
    {
        // The catalogue's enabled default is the first-install default.
        storage->insert(initializedKey, true);
        storage->insert(
            QStringLiteral("n0ctos.zram.enabled"),
            m_selectedSelections.value(QStringLiteral("zram")).contains(QStringLiteral("enabled")));
        storage->insert(QStringLiteral("n0ctos.zram.settings"), m_zramSettings);
    }

    emit settingsChanged();
}


void
N0ctOSSettingsViewStep::saveZramGlobalStorage()
{
    if (m_mode != QStringLiteral("install")
        || m_pageId != QStringLiteral("swap"))
    {
        return;
    }

    auto* queue = Calamares::JobQueue::instance();
    auto* storage = queue ? queue->globalStorage() : nullptr;
    if (!storage)
    {
        return;
    }

    storage->insert(QStringLiteral("n0ctos.zram.initialized"), true);
    storage->insert(
        QStringLiteral("n0ctos.zram.enabled"),
        m_selectedSelections.value(QStringLiteral("zram")).contains(QStringLiteral("enabled")));
    storage->insert(QStringLiteral("n0ctos.zram.settings"), m_zramSettings);
}


void
N0ctOSSettingsViewStep::loadZramInventory(bool)
{
    if (m_zramRefreshInFlight)
    {
        return;
    }

    m_zramRefreshInFlight = true;
    runJsonCommandAsync(
        {QStringLiteral("detect"), QStringLiteral("zram"), QStringLiteral("--json")},
        [this](bool success, QJsonObject inventory, const QString& error)
        {
            m_zramRefreshInFlight = false;
            if (!success)
            {
                setErrorMessage(tr("Could not inspect ZRAM: %1").arg(error));
                setStatus(tr("ZRAM inventory is unavailable."), true);
                cWarning() << "N0ctOS ZRAM detection failed:" << error;
                return;
            }

            m_zramInventory = inventory.toVariantMap();
            if (m_mode == QStringLiteral("modify"))
            {
                QStringList installed = m_originalSelections.value(QStringLiteral("zram"));
                QStringList selected = m_selectedSelections.value(QStringLiteral("zram"));
                const bool packageInstalled = inventory.value(QStringLiteral("package_installed")).toBool();
                if (packageInstalled)
                {
                    if (!installed.contains(QStringLiteral("enabled")))
                    {
                        installed.append(QStringLiteral("enabled"));
                    }
                    if (!selected.contains(QStringLiteral("enabled")))
                    {
                        selected.append(QStringLiteral("enabled"));
                    }
                }
                else
                {
                    installed.removeAll(QStringLiteral("enabled"));
                    selected.removeAll(QStringLiteral("enabled"));
                }
                m_originalSelections.insert(QStringLiteral("zram"), installed);
                m_selectedSelections.insert(QStringLiteral("zram"), selected);

                if (!m_zramSettingsLoaded && inventory.value(QStringLiteral("configured")).toBool())
                {
                    m_zramSettings = inventory.value(QStringLiteral("settings")).toObject().toVariantMap();
                    if (!m_zramSettings.isEmpty())
                    {
                        m_originalZramSettings = m_zramSettings;
                        m_zramSettingsLoaded = true;
                    }
                }
            }

            emit inventoryChanged();
            emit settingsChanged();

            if (inventory.value(QStringLiteral("active_zram")).toBool())
            {
                setStatus(
                    tr("ZRAM is active. Configuration changes can be saved, but an active swap device will never be reset while it holds data."),
                    true);
            }
            else if (inventory.value(QStringLiteral("zswap_enabled")).toBool())
            {
                setStatus(
                    tr("ZRAM inventory is ready. ZSWAP is also enabled; review whether you need both compressed-memory layers."),
                    true);
            }
            else
            {
                setStatus(
                    tr("ZRAM inventory is ready. Choose a preset or customise the configuration, then Apply."),
                    true);
            }
        });
}


void
N0ctOSSettingsViewStep::loadBackendData()
{
    m_reconciliationNotice.clear();
    setStatus(tr("Loading the N0ctOS component catalogue…"), false);

    const auto statusWithNotice = [this](const QString& message)
    {
        return m_reconciliationNotice.isEmpty()
            ? message
            : message + QStringLiteral(" ") + m_reconciliationNotice;
    };

    const auto finishPage = [this, statusWithNotice]()
    {
        if (m_pageId == QStringLiteral("advanced"))
        {
            runJsonCommandAsync(
                {QStringLiteral("detect"), QStringLiteral("hardware"), QStringLiteral("--mode"), m_mode, QStringLiteral("--json")},
                [this, statusWithNotice](bool hardwareOk, QJsonObject hardware, const QString& hardwareError)
                {
                    if (hardwareOk)
                    {
                        loadHardware(hardware);
                    }
                    else
                    {
                        cWarning() << "N0ctOS hardware inventory is unavailable:" << hardwareError;
                    }

                    runJsonCommandAsync(
                        {QStringLiteral("detect"), QStringLiteral("kernels"), QStringLiteral("--json")},
                        [this, hardwareOk, statusWithNotice](bool kernelsOk, QJsonObject kernels, const QString& kernelError)
                        {
                            if (kernelsOk)
                            {
                                loadKernels(kernels);
                            }
                            else
                            {
                                cWarning() << "N0ctOS kernel inventory is unavailable:" << kernelError;
                                if (m_mode == QStringLiteral("install"))
                                {
                                    m_selectedKernels = {QStringLiteral("linux-zen")};
                                    m_selectedHeaders = m_selectedKernels;
                                    emit settingsChanged();
                                }
                            }

                            const QString status = !hardwareOk && !kernelsOk
                                ? tr("Settings are ready, but hardware and kernel inventories could not be loaded.")
                                : (!hardwareOk
                                    ? tr("Settings are ready. Hardware inventory could not be loaded.")
                                    : (!kernelsOk
                                        ? tr("Settings are ready. Kernel inventory could not be loaded.")
                                        : tr("Settings are ready. Review the selections before continuing.")));
                            setStatus(statusWithNotice(status), true);
                            if (m_mode == QStringLiteral("modify"))
                            {
                                loadServices();
                            }
                        });
                });
            return;
        }

        const QString domainId = m_pageId == QStringLiteral("updates")
            ? QStringLiteral("automatic_updates")
            : (m_pageId == QStringLiteral("environments")
                ? QStringLiteral("environments")
                : (m_pageId == QStringLiteral("sessions")
                    ? QStringLiteral("sessions") : QStringLiteral("zram")));
        int optionCount = 0;
        for (const QVariant& domainValue : m_domainRows)
        {
            const QVariantMap domain = domainValue.toMap();
            if (domain.value(QStringLiteral("id")).toString() == domainId)
            {
                optionCount = domain.value(QStringLiteral("options")).toList().size();
                break;
            }
        }

        if (m_pageId == QStringLiteral("swap"))
        {
            loadZramInventory();
            return;
        }
        else if (m_pageId == QStringLiteral("environments"))
        {
            setStatus(statusWithNotice(
                tr("Loaded %1 environment profiles. Select components and settings, then use Apply to reconcile the system.")
                    .arg(m_environmentProfileRows.size())), true);
        }
        else if (m_pageId == QStringLiteral("sessions"))
        {
            int sessionOptions = 0;
            for (const QVariant& value : m_domainRows)
            {
                const QString id = value.toMap().value(QStringLiteral("id")).toString();
                if (id == QStringLiteral("window_managers")
                    || id == QStringLiteral("desktop_environments")
                    || id == QStringLiteral("greeters"))
                {
                    sessionOptions += value.toMap().value(QStringLiteral("options")).toList().size();
                }
            }
            setStatus(statusWithNotice(
                tr("Loaded %1 session and greeter options. Select the components you want and apply changes.")
                    .arg(sessionOptions)), true);
        }
        else if (optionCount == 0)
        {
            setStatus(statusWithNotice(
                tr("No reviewed update policies are published yet. No update timer or background service will be created.")), true);
        }
        else
        {
            setStatus(statusWithNotice(
                tr("Loaded %1 reviewed update policies. Select a policy and continue to apply it.")
                    .arg(optionCount)), true);
        }
    };

    const auto loadModifyInventory = [this, finishPage]()
    {
        if (m_mode != QStringLiteral("modify"))
        {
            finishPage();
            return;
        }

        const auto loadStoredState = [this, finishPage](bool environmentReconciled, const QString& reconcileError)
        {
            runJsonCommandAsync(
                {QStringLiteral("status"), QStringLiteral("--json")},
                [this, finishPage, environmentReconciled, reconcileError](
                    bool statusOk, QJsonObject status, const QString& statusError)
                {
                    if (!statusOk)
                    {
                        setStatus(tr("Could not read the existing N0ctOS configuration: %1").arg(statusError), true);
                        cWarning() << "Could not load existing N0ctOS settings:" << statusError;
                        return;
                    }

                    loadInstalledState(status);
                    if ((m_pageId != QStringLiteral("environments")
                         && m_pageId != QStringLiteral("sessions"))
                        || environmentReconciled)
                    {
                        finishPage();
                        return;
                    }

                    if (!reconcileError.isEmpty())
                    {
                        cWarning() << "Could not reconcile installed component ownership:" << reconcileError;
                    }

                    // Read-only fallback keeps the model useful when persistent
                    // reconciliation is unavailable or denied.
                    const QString inventoryKind = m_pageId == QStringLiteral("sessions")
                        ? QStringLiteral("sessions")
                        : QStringLiteral("environments");
                    runJsonCommandAsync(
                        {QStringLiteral("detect"), inventoryKind, QStringLiteral("--json")},
                        [this, finishPage, inventoryKind](
                            bool inventoryOk, QJsonObject physicalInventory, const QString& inventoryError)
                        {
                            if (inventoryOk && physicalInventory.value(QStringLiteral("available")).toBool())
                            {
                                if (inventoryKind == QStringLiteral("environments"))
                                {
                                    const QStringList installed = jsonStringList(
                                        physicalInventory.value(QStringLiteral("components")));
                                    if (installed != m_originalSelections.value(QStringLiteral("environments")))
                                    {
                                        m_reconciliationNotice = tr(
                                            "Saved environment state differs from installed packages; the page now reflects the detected packages.");
                                    }
                                    m_originalSelections.insert(QStringLiteral("environments"), installed);
                                    m_selectedSelections.insert(QStringLiteral("environments"), installed);
                                }
                                else
                                {
                                    const QJsonObject components = physicalInventory.value(
                                        QStringLiteral("components")).toObject();
                                    for (const QString& domain : {
                                             QStringLiteral("window_managers"),
                                             QStringLiteral("desktop_environments"),
                                             QStringLiteral("greeters")})
                                    {
                                        const QStringList installed = jsonStringList(components.value(domain));
                                        if (installed != m_originalSelections.value(domain))
                                        {
                                            m_reconciliationNotice = tr(
                                                "Saved session state differs from installed packages; the page now reflects the detected packages.");
                                        }
                                        m_originalSelections.insert(domain, installed);
                                        m_selectedSelections.insert(domain, installed);
                                    }
                                    const QString detectedDefault = physicalInventory.value(
                                        QStringLiteral("default_greeter")).toString();
                                    if (detectedDefault != m_originalDefaultGreeter)
                                    {
                                        m_reconciliationNotice = tr(
                                            "The saved default greeter differs from the active display-manager service; the page now reflects the active service.");
                                    }
                                    m_defaultGreeter = detectedDefault;
                                    m_originalDefaultGreeter = detectedDefault;
                                }
                                emit settingsChanged();
                            }
                            else if (!inventoryError.isEmpty())
                            {
                                cWarning() << "Could not detect installed session/environment packages:"
                                           << inventoryError;
                            }

                            finishPage();
                        });
                });
        };

        if (m_pageId != QStringLiteral("environments")
            && m_pageId != QStringLiteral("sessions"))
        {
            loadStoredState(false, QString{});
            return;
        }

        const QString inventoryKind = m_pageId == QStringLiteral("sessions")
            ? QStringLiteral("sessions")
            : QStringLiteral("environments");
        runJsonCommandAsync(
            {QStringLiteral("reconcile"), inventoryKind, QStringLiteral("--json")},
            [this, loadStoredState](bool success, QJsonObject result, const QString& error)
            {
                const bool reconciled = success && result.value(QStringLiteral("available")).toBool();
                if (reconciled && result.value(QStringLiteral("updated")).toBool())
                {
                    m_reconciliationNotice = tr(
                        "External package changes were detected; saved ownership now matches the installed software.");
                }
                loadStoredState(
                    reconciled,
                    success ? QStringLiteral("package inventory was unavailable") : error);
            });
    };

    runJsonCommandAsync(
        {QStringLiteral("catalog"), QStringLiteral("--json")},
        [this, loadModifyInventory](bool success, QJsonObject catalog, const QString& error)
        {
            if (!success)
            {
                setStatus(tr("Could not load the N0ctOS component catalogue: %1").arg(error), true);
                cWarning() << "N0ctOS settings catalogue unavailable:" << error;
                return;
            }

            loadCatalog(catalog);
            loadModifyInventory();
        });
}


void
N0ctOSSettingsViewStep::loadCatalog(const QJsonObject& catalog)
{
    m_domainRows.clear();
    m_environmentProfileRows = catalog.value(QStringLiteral("environment_profiles")).toArray().toVariantList();
    const QJsonObject domainDefinitions = catalog.value(QStringLiteral("domains")).toObject();

    for (auto it = domainDefinitions.begin(); it != domainDefinitions.end(); ++it)
    {
        const QJsonObject definition = it.value().toObject();
        if (definition.value(QStringLiteral("scope")).toString() != QStringLiteral("system"))
        {
            continue;
        }

        const QString domainId = it.key();
        if (domainId == QStringLiteral("hardware") || domainId == QStringLiteral("kernels"))
        {
            continue;
        }

        const QJsonObject optionDefinitions = definition.value(QStringLiteral("options")).toObject();
        QVariantList options;
        for (auto optionIt = optionDefinitions.begin(); optionIt != optionDefinitions.end(); ++optionIt)
        {
            const QJsonObject option = optionIt.value().toObject();
            const QString label = option.value(QStringLiteral("label")).toString(
                option.value(QStringLiteral("name")).toString(humanize(optionIt.key())));
            options.append(QVariantMap{
                {QStringLiteral("id"), optionIt.key()},
                {QStringLiteral("label"), label},
                {QStringLiteral("description"), option.value(QStringLiteral("description")).toString()},
                {QStringLiteral("profileId"), option.value(QStringLiteral("profile")).toString()},
                {QStringLiteral("category"), option.value(QStringLiteral("category")).toString()},
                {QStringLiteral("group"), option.value(QStringLiteral("group")).toString()},
                {QStringLiteral("serviceUnit"), option.value(QStringLiteral("service_unit")).toString()},
                {QStringLiteral("sharedId"), option.value(QStringLiteral("shared_id")).toString()},
                {QStringLiteral("requires"), jsonStringList(option.value(QStringLiteral("requires")))},
                {QStringLiteral("conflicts"), jsonStringList(option.value(QStringLiteral("conflicts")))},
                {QStringLiteral("recommended"), option.value(QStringLiteral("recommended")).toBool(false)},
                {QStringLiteral("upstreamUrl"), option.value(QStringLiteral("upstream_url")).toString()},
                {QStringLiteral("warning"), option.value(QStringLiteral("warning")).toString()}
            });
        }

        std::stable_sort(options.begin(), options.end(),
            [](const QVariant& left, const QVariant& right)
            {
                return QString::localeAwareCompare(
                    left.toMap().value(QStringLiteral("label")).toString().toCaseFolded(),
                    right.toMap().value(QStringLiteral("label")).toString().toCaseFolded()) < 0;
            });

        const QString label = definition.value(QStringLiteral("label")).toString(humanize(domainId));
        const bool advanced = definition.value(QStringLiteral("advanced")).toBool(false);
        m_domainRows.append(QVariantMap{
            {QStringLiteral("id"), domainId},
            {QStringLiteral("label"), label},
            {QStringLiteral("description"), definition.value(QStringLiteral("description")).toString()},
            {QStringLiteral("selection"), definition.value(QStringLiteral("selection")).toString(QStringLiteral("multiple"))},
            {QStringLiteral("advanced"), advanced},
            {QStringLiteral("options"), options}
        });

        m_originalSelections.insert(domainId, {});
        QStringList defaults;
        if (m_mode == QStringLiteral("install"))
        {
            const QJsonValue defaultValue = definition.value(QStringLiteral("default"));
            if (defaultValue.isArray())
            {
                defaults = jsonStringList(defaultValue);
            }
            else if (defaultValue.isString() && !defaultValue.toString().isEmpty())
            {
                defaults.append(defaultValue.toString());
            }
        }
        m_selectedSelections.insert(domainId, defaults);
        if (domainId == QStringLiteral("zram") && m_zramSettings.isEmpty())
        {
            m_zramSettings = {
                {QStringLiteral("preset"), QStringLiteral("recommended")},
                {QStringLiteral("size_mode"), QStringLiteral("auto")},
                {QStringLiteral("size_percent"), 50},
                {QStringLiteral("size_mib"), 4096},
                {QStringLiteral("compression_algorithm"), QStringLiteral("auto")},
                {QStringLiteral("swap_priority"), 100}
            };
            m_originalZramSettings = m_zramSettings;
        }
        if (domainId == QStringLiteral("environments"))
        {
            m_initialEnvironmentSelections = defaults;
        }
    }
    // Defaults are shared with the final Advanced step. This ensures that
    // toggling ZRAM off in its own page is respected by the later install job.
    if (m_mode == QStringLiteral("install")
        && (m_pageId == QStringLiteral("swap") || m_pageId == QStringLiteral("advanced")))
    {
        syncZramGlobalStorage();
    }

    // Notify QML after the asynchronous catalogue has populated its model.
    emit settingsChanged();
}

void
N0ctOSSettingsViewStep::loadInstalledState(const QJsonObject& status)
{
    const QJsonObject system = status.value(QStringLiteral("system")).toObject();
    const QJsonObject installed = system.value(QStringLiteral("installed")).toObject();
    for (auto it = installed.begin(); it != installed.end(); ++it)
    {
        const QStringList values = jsonStringList(it.value());
        m_originalSelections.insert(it.key(), values);
        m_selectedSelections.insert(it.key(), values);
    }

    const QJsonObject settings = system.value(QStringLiteral("settings")).toObject();
    m_environmentSettings = settings.value(QStringLiteral("environments")).toObject().toVariantMap();
    m_originalEnvironmentSettings = m_environmentSettings;
    const QJsonObject sessions = settings.value(QStringLiteral("sessions")).toObject();
    m_defaultGreeter = sessions.value(QStringLiteral("default_greeter")).toString();
    m_originalDefaultGreeter = m_defaultGreeter;
    if (settings.value(QStringLiteral("zram")).isObject()
        && !settings.value(QStringLiteral("zram")).toObject().isEmpty())
    {
        m_zramSettings = settings.value(QStringLiteral("zram")).toObject().toVariantMap();
        m_originalZramSettings = m_zramSettings;
        m_zramSettingsLoaded = true;
    }
    m_powerSettings = settings.value(QStringLiteral("power")).toObject().toVariantMap();
    m_originalPowerSettings = m_powerSettings;
    m_savedSettings = settings.value(QStringLiteral("setup")).toObject().toVariantMap();
    const QString savedProfile = m_savedSettings.value(QStringLiteral("profile")).toString();
    if (savedProfile == QStringLiteral("recommended") || savedProfile == QStringLiteral("advanced"))
    {
        m_profile = savedProfile;
    }

    const QString savedHardwareMode = m_savedSettings.value(QStringLiteral("hardware")).toMap()
        .value(QStringLiteral("mode")).toString();
    if (savedHardwareMode == QStringLiteral("auto") || savedHardwareMode == QStringLiteral("manual"))
    {
        m_hardwareMode = savedHardwareMode;
    }
    // Recommended mode is intentionally automatic. Do not restore a hidden
    // advanced-only manual state and leave both radio buttons unchecked.
    if (m_profile == QStringLiteral("recommended"))
    {
        m_hardwareMode = QStringLiteral("auto");
    }

    const QVariantMap savedKernels = m_savedSettings.value(QStringLiteral("kernels")).toMap();
    m_hasSavedKernelSelection = savedKernels.contains(QStringLiteral("selected"));
    m_hasSavedHeaderSelection = savedKernels.contains(QStringLiteral("headers"));
    if (m_hasSavedKernelSelection)
    {
        m_selectedKernels = savedKernels.value(QStringLiteral("selected")).toStringList();
    }
    if (m_hasSavedHeaderSelection)
    {
        m_selectedHeaders = savedKernels.value(QStringLiteral("headers")).toStringList();
    }
    // The environment/domain Q_PROPERTY values derive from this stored state.
    emit settingsChanged();
}

QVariantList
N0ctOSSettingsViewStep::hardwareCards() const
{
    QVariantList result = m_hardwareCards;
    if (m_mode != QStringLiteral("install") || m_driverSelections.isEmpty())
    {
        return result;
    }

    for (QVariant& value : result)
    {
        QVariantMap card = value.toMap();
        const QString id = card.value(QStringLiteral("id")).toString();
        if (m_driverSelections.contains(id))
        {
            card.insert(QStringLiteral("selectedId"), m_driverSelections.value(id));
            value = card;
        }
    }
    return result;
}

void
N0ctOSSettingsViewStep::loadHardware(const QJsonObject& hardware)
{
    const QJsonObject cpu = hardware.value(QStringLiteral("cpu")).toObject();
    const QJsonObject graphics = hardware.value(QStringLiteral("graphics")).toObject();
    m_hardwareSummary = QVariantMap{
        {QStringLiteral("cpu"), cpu.toVariantMap()},
        {QStringLiteral("virtualization"), hardware.value(QStringLiteral("virtualization")).toObject().toVariantMap()},
        {QStringLiteral("summary"), hardware.value(QStringLiteral("summary")).toObject().toVariantMap()},
        {QStringLiteral("microcodeRecommendation"), cpu.value(QStringLiteral("microcode_recommendation")).toObject().toVariantMap()}
    };
    m_hardwareRecommendations = graphics.value(QStringLiteral("recommendations")).toArray().toVariantList();
    m_hardwareCards = hardware.value(QStringLiteral("driver_cards")).toArray().toVariantList();

    if (m_mode == QStringLiteral("install"))
    {
        if (auto* queue = Calamares::JobQueue::instance())
        {
            if (auto* storage = queue->globalStorage())
            {
                m_driverSelections = storage->value(
                    QStringLiteral("n0ctos.driverProfiles")).toMap();
            }
        }
    }

    m_hardwareDevices.clear();
    const QJsonArray devices = hardware.value(QStringLiteral("pci_devices")).toArray();
    for (const QJsonValue& value : devices)
    {
        if (!value.isObject())
        {
            continue;
        }
        const QJsonObject device = value.toObject();
        m_hardwareDevices.append(QVariantMap{
            {QStringLiteral("address"), device.value(QStringLiteral("address")).toString()},
            {QStringLiteral("type"), device.value(QStringLiteral("type")).toString()},
            {QStringLiteral("vendor"), device.value(QStringLiteral("vendor")).toString()},
            {QStringLiteral("deviceId"), device.value(QStringLiteral("device_id")).toString()},
            {QStringLiteral("driver"), device.value(QStringLiteral("driver")).toString()}
        });
    }
    emit inventoryChanged();
}

void
N0ctOSSettingsViewStep::loadKernels(const QJsonObject& inventory)
{
    // A successful CLI invocation is not sufficient: pacman -Qq can fail on
    // an incomplete target or damaged package database while the detector
    // still returns an otherwise valid JSON document. Treat that inventory
    // as unknown so Modify never overwrites persisted selections with empties.
    if (!inventory.value(QStringLiteral("package_database_available")).toBool(false))
    {
        cWarning() << "N0ctOS kernel inventory is incomplete: package database unavailable.";
        if (m_mode == QStringLiteral("install") && m_selectedKernels.isEmpty())
        {
            // The target is still empty in fresh-install mode. Preserve the
            // documented default even when the live ISO package DB is unreadable.
            m_selectedKernels = {QStringLiteral("linux-zen")};
            m_selectedHeaders = m_selectedKernels;
        }
        return;
    }

    m_kernelInventoryLoaded = true;
    m_kernelRows.clear();
    const QStringList detectedCustomKernels =
        jsonStringList(inventory.value(QStringLiteral("additional_installed_kernels")));
    // Inventory describes the live ISO in fresh-install mode, not the target.
    // Preserve custom kernels only when modifying the currently booted system.
    m_customKernels = m_mode == QStringLiteral("modify")
        ? detectedCustomKernels
        : QStringList{};

    QStringList detectedInstalled;
    QStringList detectedHeaders;
    const QJsonArray profiles = inventory.value(QStringLiteral("profiles")).toArray();
    for (const QJsonValue& value : profiles)
    {
        const QJsonObject profile = value.toObject();
        const QString id = profile.value(QStringLiteral("id")).toString();
        if (profile.value(QStringLiteral("installed")).toBool())
        {
            detectedInstalled.append(id);
        }
        if (profile.value(QStringLiteral("headers_installed")).toBool())
        {
            detectedHeaders.append(id);
        }
    }

    if (m_mode == QStringLiteral("modify"))
    {
        if (!m_hasSavedKernelSelection)
        {
            m_selectedKernels = detectedInstalled;
            if (m_selectedKernels.isEmpty())
            {
                m_selectedKernels = m_customKernels;
            }
        }
        for (const QString& customKernel : m_customKernels)
        {
            if (!m_selectedKernels.contains(customKernel))
            {
                m_selectedKernels.append(customKernel);
            }
        }
        if (!m_hasSavedHeaderSelection)
        {
            m_selectedHeaders = detectedHeaders;
        }
    }
    else if (m_selectedKernels.isEmpty())
    {
        m_selectedKernels = {inventory.value(QStringLiteral("default_for_fresh_install")).toString(
            QStringLiteral("linux-zen"))};
        m_selectedHeaders = m_selectedKernels;
    }

    // A fresh install targets an empty system; never treat the live ISO's
    // kernel packages as already installed in the destination.
    m_installedKernels = m_mode == QStringLiteral("modify")
        ? detectedInstalled + m_customKernels
        : QStringList{};
    m_installedHeaders = m_mode == QStringLiteral("modify")
        ? detectedHeaders
        : QStringList{};

    for (const QJsonValue& value : profiles)
    {
        QJsonObject profile = value.toObject();
        const QString id = profile.value(QStringLiteral("id")).toString();
        m_kernelRows.append(QVariantMap{
            {QStringLiteral("id"), id},
            {QStringLiteral("label"), humanize(id)},
            {QStringLiteral("package"), profile.value(QStringLiteral("package")).toString()},
            {QStringLiteral("headersPackage"), profile.value(QStringLiteral("headers_package")).toString()},
            {QStringLiteral("installed"),
                m_mode == QStringLiteral("modify") && profile.value(QStringLiteral("installed")).toBool()},
            {QStringLiteral("running"),
                m_mode == QStringLiteral("modify") && profile.value(QStringLiteral("running")).toBool()},
            {QStringLiteral("selected"), m_selectedKernels.contains(id)},
            {QStringLiteral("headersSelected"), m_selectedHeaders.contains(id)}
        });
    }

    emit inventoryChanged();
}

QVariantList
N0ctOSSettingsViewStep::domains() const
{
    QVariantList result;
    for (const QVariant& domainValue : m_domainRows)
    {
        QVariantMap domain = domainValue.toMap();
        const QString domainId = domain.value(QStringLiteral("id")).toString();
        QVariantList options;
        for (const QVariant& optionValue : domain.value(QStringLiteral("options")).toList())
        {
            QVariantMap option = optionValue.toMap();
            const QString optionId = option.value(QStringLiteral("id")).toString();
            option.insert(QStringLiteral("selected"), m_selectedSelections.value(domainId).contains(optionId));
            option.insert(QStringLiteral("installed"), m_originalSelections.value(domainId).contains(optionId));
            options.append(option);
        }
        domain.insert(QStringLiteral("options"), options);
        result.append(domain);
    }
    return result;
}

QVariantList
N0ctOSSettingsViewStep::availableGreeters() const
{
    QVariantList result;
    // Include newly selected greeters as well as already-installed ones.
    // This lets users install a new manager and make it the default in one apply.
    const QStringList available = m_selectedSelections.value(QStringLiteral("greeters"));

    for (const QVariant& domainValue : m_domainRows)
    {
        const QVariantMap domain = domainValue.toMap();
        if (domain.value(QStringLiteral("id")).toString() != QStringLiteral("greeters"))
        {
            continue;
        }

        for (const QVariant& optionValue : domain.value(QStringLiteral("options")).toList())
        {
            const QVariantMap option = optionValue.toMap();
            const QString id = option.value(QStringLiteral("id")).toString();
            if (available.contains(id))
            {
                result.append(QVariantMap{
                    {QStringLiteral("id"), id},
                    {QStringLiteral("label"), option.value(QStringLiteral("label")).toString()},
                    {QStringLiteral("serviceUnit"), option.value(QStringLiteral("serviceUnit")).toString()}
                });
            }
        }
        break;
    }
    return result;
}

bool
N0ctOSSettingsViewStep::sessionHasChanges() const
{
    const QStringList domains{
        QStringLiteral("window_managers"),
        QStringLiteral("desktop_environments"),
        QStringLiteral("greeters")
    };
    for (const QString& domain : domains)
    {
        QStringList baseline = m_originalSelections.value(domain);
        if (m_mode == QStringLiteral("install") && m_sessionsApplyRequested)
        {
            baseline = m_sessionsQueuedSelections.value(domain);
        }
        if (m_selectedSelections.value(domain) != baseline)
        {
            return true;
        }
    }

    const QString defaultBaseline =
        m_mode == QStringLiteral("install") && m_sessionsApplyRequested
            ? m_queuedDefaultGreeter
            : m_originalDefaultGreeter;
    return m_defaultGreeter != defaultBaseline;
}

QVariantList
N0ctOSSettingsViewStep::environmentProfiles() const
{
    QVariantList result;
    const QStringList installed = m_originalSelections.value(QStringLiteral("environments"));
    const QStringList selected = m_selectedSelections.value(QStringLiteral("environments"));
    const QStringList selectionBaseline = m_mode == QStringLiteral("install")
        ? (m_environmentApplyRequested ? m_environmentQueuedSelections : m_initialEnvironmentSelections)
        : installed;
    const QVariantMap settingsBaseline =
        m_mode == QStringLiteral("install") && m_environmentApplyRequested
            ? m_queuedEnvironmentSettings
            : m_originalEnvironmentSettings;

    QVariantMap optionDefinitions;
    for (const QVariant& domainValue : m_domainRows)
    {
        const QVariantMap domain = domainValue.toMap();
        if (domain.value(QStringLiteral("id")).toString() != QStringLiteral("environments"))
        {
            continue;
        }
        for (const QVariant& optionValue : domain.value(QStringLiteral("options")).toList())
        {
            const QVariantMap option = optionValue.toMap();
            optionDefinitions.insert(option.value(QStringLiteral("id")).toString(), option);
        }
        break;
    }

    QMap<QString, QString> profileLabels;
    for (const QVariant& profileValue : m_environmentProfileRows)
    {
        const QVariantMap profile = profileValue.toMap();
        const QString profileId = profile.value(QStringLiteral("id")).toString();
        const QString category = humanize(profile.value(QStringLiteral("category")).toString());
        const QString label = profile.value(QStringLiteral("label")).toString();
        profileLabels.insert(profileId, category + QStringLiteral(" · ") + label);
    }

    for (const QVariant& profileValue : m_environmentProfileRows)
    {
        QVariantMap profile = profileValue.toMap();
        const QString profileId = profile.value(QStringLiteral("id")).toString();
        QVariantList groups;
        int selectedCount = 0;
        int installedCount = 0;
        int pendingCount = 0;

        for (const QVariant& groupValue : profile.value(QStringLiteral("groups")).toList())
        {
            QVariantMap group = groupValue.toMap();
            QVariantList items;
            for (const QVariant& componentValue : group.value(QStringLiteral("components")).toList())
            {
                const QString componentId = componentValue.toString();
                QVariantMap component = optionDefinitions.value(componentId).toMap();
                if (component.isEmpty())
                {
                    continue;
                }

                const bool ownSelected = selected.contains(componentId);
                const bool directInstalled = installed.contains(componentId);
                const QString sharedId = component.value(QStringLiteral("sharedId")).toString();
                QStringList owners;
                QStringList sharedOwners;
                QStringList dependencyOwners;
                bool sharedInstalled = false;

                const QString componentReference =
                    QStringLiteral("environments.%1").arg(componentId);
                for (auto it = optionDefinitions.cbegin(); it != optionDefinitions.cend(); ++it)
                {
                    const QVariantMap other = it.value().toMap();
                    const QString otherId = it.key();
                    const bool sharedResource = !sharedId.isEmpty()
                        && other.value(QStringLiteral("sharedId")).toString() == sharedId;
                    const bool dependency = other.value(QStringLiteral("requires"))
                        .toStringList().contains(componentReference);
                    if (!sharedResource && !dependency)
                    {
                        continue;
                    }

                    if (installed.contains(otherId))
                    {
                        sharedInstalled = true;
                    }
                    if (otherId != componentId && selected.contains(otherId))
                    {
                        const QString ownerProfile = other.value(QStringLiteral("profileId")).toString();
                        const QString ownerLabel = profileLabels.value(
                            ownerProfile, humanize(ownerProfile));
                        if (!ownerLabel.isEmpty())
                        {
                            if (sharedResource && !sharedOwners.contains(ownerLabel))
                            {
                                sharedOwners.append(ownerLabel);
                            }
                            if (dependency && !dependencyOwners.contains(ownerLabel))
                            {
                                dependencyOwners.append(ownerLabel);
                            }
                            if (!owners.contains(ownerLabel))
                            {
                                owners.append(ownerLabel);
                            }
                        }
                    }
                }

                // Required dependencies cannot be unchecked even when the
                // resolver added them to the selected state implicitly.
                // Shared editors remain removable from this profile while
                // another profile owns its own selection.
                const bool locked = !dependencyOwners.isEmpty()
                    || (!ownSelected && !sharedOwners.isEmpty());
                const bool effectiveSelected = ownSelected || !owners.isEmpty();
                const bool effectiveInstalled = directInstalled || sharedInstalled;
                const bool selectionPending = ownSelected != selectionBaseline.contains(componentId);

                QString state;
                if (locked)
                {
                    state = tr("Required by %1").arg(owners.join(QStringLiteral(", ")));
                }
                else if (selectionPending && ownSelected && effectiveInstalled)
                {
                    state = tr("Add profile ownership");
                }
                else if (selectionPending && ownSelected)
                {
                    state = tr("Will install");
                }
                else if (selectionPending && !ownSelected && sharedInstalled)
                {
                    state = tr("Will detach; still used elsewhere");
                }
                else if (selectionPending && !ownSelected)
                {
                    state = tr("Will remove");
                }
                else if (effectiveInstalled)
                {
                    state = tr("Installed");
                }
                else if (ownSelected && m_mode == QStringLiteral("install") && m_environmentApplyRequested)
                {
                    state = tr("Queued for installation");
                }
                else
                {
                    state = tr("Optional");
                }

                if (effectiveSelected) ++selectedCount;
                if (effectiveInstalled) ++installedCount;
                if (selectionPending) ++pendingCount;

                QStringList selectedConflictLabels;
                for (const QString& conflictReference :
                     component.value(QStringLiteral("conflicts")).toStringList())
                {
                    const QStringList parts = conflictReference.split(QLatin1Char('.'));
                    if (parts.size() != 2 || parts.at(0) != QStringLiteral("environments")
                        || !selected.contains(parts.at(1)))
                    {
                        continue;
                    }
                    const QVariantMap conflict = optionDefinitions.value(parts.at(1)).toMap();
                    QString label = conflict.value(QStringLiteral("label")).toString();
                    if (label.isEmpty())
                    {
                        label = humanize(parts.at(1));
                    }
                    if (!label.isEmpty() && !selectedConflictLabels.contains(label))
                    {
                        selectedConflictLabels.append(label);
                    }
                }
                component.insert(QStringLiteral("conflictText"),
                                 selectedConflictLabels.join(QStringLiteral(", ")));
                component.insert(QStringLiteral("hasConflict"), !selectedConflictLabels.isEmpty());
                component.insert(QStringLiteral("selected"), ownSelected);
                component.insert(QStringLiteral("effectiveSelected"), effectiveSelected);
                component.insert(QStringLiteral("installed"), effectiveInstalled);
                component.insert(QStringLiteral("locked"), locked);
                component.insert(QStringLiteral("pending"), selectionPending);
                component.insert(QStringLiteral("owners"), owners);
                component.insert(QStringLiteral("ownerText"), owners.join(QStringLiteral(", ")));
                component.insert(QStringLiteral("state"), state);
                items.append(component);
            }
            group.insert(QStringLiteral("items"), items);
            groups.append(group);
        }

        QVariantMap currentProfileSettings = m_environmentSettings.value(profileId).toMap();
        const QVariantMap originalProfileSettings = settingsBaseline.value(profileId).toMap();
        QVariantList settingRows;
        for (const QVariant& settingValue : profile.value(QStringLiteral("settings")).toList())
        {
            QVariantMap setting = settingValue.toMap();
            const QString settingId = setting.value(QStringLiteral("id")).toString();
            const QVariant defaultValue = setting.value(QStringLiteral("default"));
            const QVariant currentValue = currentProfileSettings.contains(settingId)
                ? currentProfileSettings.value(settingId)
                : defaultValue;
            const QVariant originalValue = originalProfileSettings.contains(settingId)
                ? originalProfileSettings.value(settingId)
                : defaultValue;
            if (currentValue != originalValue)
            {
                ++pendingCount;
            }
            setting.insert(QStringLiteral("currentValue"), currentValue);
            settingRows.append(setting);
        }

        profile.insert(QStringLiteral("groups"), groups);
        profile.insert(QStringLiteral("settings"), settingRows);
        profile.insert(QStringLiteral("systemChanges"), profile.value(QStringLiteral("system_changes")));
        profile.insert(QStringLiteral("selectedCount"), selectedCount);
        profile.insert(QStringLiteral("installedCount"), installedCount);
        profile.insert(QStringLiteral("pendingCount"), pendingCount);
        profile.insert(QStringLiteral("hasChanges"), pendingCount > 0);
        result.append(profile);
    }
    return result;
}

int
N0ctOSSettingsViewStep::environmentPendingCount() const
{
    int result = 0;
    for (const QVariant& profileValue : environmentProfiles())
    {
        result += profileValue.toMap().value(QStringLiteral("pendingCount")).toInt();
    }
    return result;
}

QVariantList
N0ctOSSettingsViewStep::powerBatteries() const
{
    QVariantList result;
    const QVariantMap ranges = m_powerSettings.value(QStringLiteral("battery_ranges")).toMap();
    for (const QVariant& value : m_powerBatteries)
    {
        QVariantMap battery = value.toMap();
        const QString id = battery.value(QStringLiteral("id")).toString();
        const QVariantMap range = ranges.value(id).toMap();
        const QVariantMap conservation = m_powerSettings
            .value(QStringLiteral("battery_conservation")).toMap();
        battery.insert(
            QStringLiteral("conservationEnabled"),
            conservation.contains(id)
                ? conservation.value(id).toBool()
                : battery.value(QStringLiteral("conservation_enabled")).toBool());
        battery.insert(
            QStringLiteral("startThreshold"),
            range.contains(QStringLiteral("start"))
                ? range.value(QStringLiteral("start"))
                : battery.value(QStringLiteral("threshold_start"), 20));
        battery.insert(
            QStringLiteral("endThreshold"),
            range.contains(QStringLiteral("end"))
                ? range.value(QStringLiteral("end"))
                : battery.value(QStringLiteral("threshold_end"), 90));
        result.append(battery);
    }
    return result;
}

QVariantList
N0ctOSSettingsViewStep::powerConservationBatteries() const
{
    QVariantList result;
    for (const QVariant& value : powerBatteries())
    {
        const QVariantMap battery = value.toMap();
        if (battery.value(QStringLiteral("conservation_supported")).toBool())
        {
            result.append(battery);
        }
    }
    return result;
}

QVariantList
N0ctOSSettingsViewStep::powerThresholdBatteries() const
{
    QVariantList result;
    for (const QVariant& value : powerBatteries())
    {
        const QVariantMap battery = value.toMap();
        if (battery.value(QStringLiteral("threshold_supported")).toBool())
        {
            result.append(battery);
        }
    }
    return result;
}

void
N0ctOSSettingsViewStep::setPowerProfile(const QString& profile)
{
    QStringList available;
    for (const QVariant& value : m_powerCapabilities.value(QStringLiteral("profiles")).toList())
    {
        available.append(value.toString());
    }
    if (!m_powerCapabilities.value(QStringLiteral("profile_control_available")).toBool()
        || !available.contains(profile))
    {
        return;
    }
    m_powerSettings.insert(QStringLiteral("profile"), profile);
    const QString current = m_powerCapabilities.value(QStringLiteral("current_profile")).toString();
    m_powerProfileEdited = profile != current;
    if (!m_powerProfileEdited && !current.isEmpty())
    {
        m_originalPowerSettings.insert(QStringLiteral("profile"), current);
    }
    emit settingsChanged();
}

void
N0ctOSSettingsViewStep::setPowerBatteryRange(
    const QString& batteryId,
    int start,
    int end)
{
    if (start < 0 || end > 100 || start >= end
        || !m_powerCapabilities.value(QStringLiteral("conflicts")).toList().isEmpty())
    {
        return;
    }

    bool supported = false;
    for (const QVariant& value : m_powerBatteries)
    {
        const QVariantMap battery = value.toMap();
        if (battery.value(QStringLiteral("id")).toString() == batteryId
            && battery.value(QStringLiteral("threshold_supported")).toBool())
        {
            supported = true;
            break;
        }
    }
    if (!supported)
    {
        return;
    }

    QVariantMap ranges = m_powerSettings.value(QStringLiteral("battery_ranges")).toMap();
    ranges.insert(batteryId, QVariantMap{
        {QStringLiteral("start"), start},
        {QStringLiteral("end"), end}
    });
    m_powerSettings.insert(QStringLiteral("battery_ranges"), ranges);
    emit settingsChanged();
    emit inventoryChanged();
}

void
N0ctOSSettingsViewStep::setPowerConservationMode(const QString& batteryId, bool enabled)
{
    bool supported = false;
    for (const QVariant& value : m_powerBatteries)
    {
        const QVariantMap battery = value.toMap();
        if (battery.value(QStringLiteral("id")).toString() == batteryId
            && battery.value(QStringLiteral("conservation_supported")).toBool())
        {
            supported = true;
            break;
        }
    }
    if (!supported
        || !m_powerCapabilities.value(QStringLiteral("conflicts")).toList().isEmpty())
    {
        return;
    }

    QVariantMap modes = m_powerSettings.value(QStringLiteral("battery_conservation")).toMap();
    modes.insert(batteryId, enabled);
    m_powerSettings.insert(QStringLiteral("battery_conservation"), modes);
    emit settingsChanged();
}

void
N0ctOSSettingsViewStep::setPowerCpuGovernor(const QString& governor)
{
    QStringList available;
    for (const QVariant& value : m_powerCapabilities.value(QStringLiteral("cpu")).toMap()
             .value(QStringLiteral("governors")).toList())
    {
        available.append(value.toString());
    }
    if (!available.contains(governor)
        || m_powerCapabilities.value(QStringLiteral("controller")).toString() != QStringLiteral("sysfs"))
    {
        return;
    }
    QVariantMap cpu = m_powerSettings.value(QStringLiteral("cpu")).toMap();
    cpu.insert(QStringLiteral("governor"), governor);
    m_powerSettings.insert(QStringLiteral("cpu"), cpu);
    emit settingsChanged();
}

void
N0ctOSSettingsViewStep::setPowerCpuEpp(const QString& epp)
{
    QStringList available;
    for (const QVariant& value : m_powerCapabilities.value(QStringLiteral("cpu")).toMap()
             .value(QStringLiteral("epp_values")).toList())
    {
        available.append(value.toString());
    }
    if (!available.contains(epp)
        || m_powerCapabilities.value(QStringLiteral("controller")).toString() != QStringLiteral("sysfs"))
    {
        return;
    }
    QVariantMap cpu = m_powerSettings.value(QStringLiteral("cpu")).toMap();
    cpu.insert(QStringLiteral("epp"), epp);
    m_powerSettings.insert(QStringLiteral("cpu"), cpu);
    emit settingsChanged();
}

void
N0ctOSSettingsViewStep::setPowerMaxPerformance(int percentage)
{
    if (percentage < 20 || percentage > 100
        || m_powerCapabilities.value(QStringLiteral("controller")).toString() != QStringLiteral("sysfs"))
    {
        return;
    }
    QVariantMap cpu = m_powerSettings.value(QStringLiteral("cpu")).toMap();
    cpu.insert(QStringLiteral("max_performance"), percentage);
    m_powerSettings.insert(QStringLiteral("cpu"), cpu);
    emit settingsChanged();
}

void
N0ctOSSettingsViewStep::applyPendingChanges()
{
    if (m_applying)
    {
        emit pendingApplyFinished(false, tr("A settings operation is already running."));
        return;
    }
    if (!m_ready)
    {
        // A page that has not finished its initial inventory load cannot
        // contain edits made by the user; leave its defaults untouched.
        emit pendingApplyFinished(true, tr("%1 has no loaded changes to apply.").arg(pageTitle()));
        return;
    }

    bool hasChanges = false;
    if (m_pageId == QStringLiteral("environments"))
    {
        hasChanges = environmentPendingCount() > 0
            || m_environmentSettings != m_originalEnvironmentSettings;
    }
    else if (m_pageId == QStringLiteral("power"))
    {
        hasChanges = powerHasChanges();
    }
    else if (m_pageId == QStringLiteral("sessions"))
    {
        hasChanges = sessionHasChanges();
    }
    else if (m_pageId == QStringLiteral("swap"))
    {
        hasChanges = zramHasChanges();
    }

    if (!hasChanges)
    {
        emit pendingApplyFinished(true, tr("%1 has no unapplied changes.").arg(pageTitle()));
        return;
    }

    // Modify-mode applications are serialized by Summary::Config. Keep the
    // completion pending until the n0ct-setup process reports its actual result.
    m_bulkApplyInProgress = m_mode == QStringLiteral("modify");

    bool accepted = false;
    if (m_pageId == QStringLiteral("environments"))
    {
        accepted = applyEnvironmentChanges();
    }
    else if (m_pageId == QStringLiteral("power"))
    {
        accepted = applyPowerChanges();
    }
    else if (m_pageId == QStringLiteral("sessions"))
    {
        accepted = applySessionChanges();
    }
    else if (m_pageId == QStringLiteral("swap"))
    {
        accepted = m_mode == QStringLiteral("modify")
            ? confirmAndApplyZramChanges()
            : applyZramChanges(false);
    }
    else
    {
        m_bulkApplyInProgress = false;
        emit pendingApplyFinished(true, tr("%1 is already staged for Setup.").arg(pageTitle()));
        return;
    }

    if (!accepted)
    {
        m_bulkApplyInProgress = false;
        emit pendingApplyFinished(false, tr("Could not apply changes on %1.").arg(pageTitle()));
        return;
    }

    if (m_mode == QStringLiteral("install") || !m_applying)
    {
        m_bulkApplyInProgress = false;
        emit pendingApplyFinished(true, m_statusMessage.isEmpty()
            ? tr("%1 changes were staged.").arg(pageTitle())
            : m_statusMessage);
    }
}

bool
N0ctOSSettingsViewStep::powerHasChanges() const
{
    return m_powerSettings != m_originalPowerSettings;
}

bool
N0ctOSSettingsViewStep::applyPowerChanges()
{
    if (m_pageId != QStringLiteral("power") || !m_ready || m_applying)
    {
        return false;
    }
    if (!powerHasChanges())
    {
        setStatus(tr("Power settings are already up to date."), true);
        return true;
    }

    const QJsonObject settingsTemplate = buildTemplate();
    if (m_mode == QStringLiteral("install"))
    {
        m_powerQueuedTemplate = settingsTemplate;
        m_powerApplyRequested = true;
        m_powerJobCreated = false;
        m_originalPowerSettings = m_powerSettings;
        emit settingsChanged();
        setStatus(
            tr("Power settings are queued for the installed system and will be applied on its first boot."),
            true);
        return true;
    }

    return startBackgroundApply(
        settingsTemplate,
        tr("Power profile and supported battery limits applied successfully."));
}

bool
N0ctOSSettingsViewStep::confirmAndApplyZramChanges()
{
    if (m_mode == QStringLiteral("install"))
    {
        return applyZramChanges(false);
    }

    QMessageBox dialog(
        QMessageBox::Warning,
        tr("Apply ZRAM changes"),
        tr("Choose when to activate the new ZRAM configuration. Applying now only attempts setup when no ZRAM block device exists. Existing devices are left untouched."),
        QMessageBox::NoButton,
        QApplication::activeWindow());
    auto* applyNow = dialog.addButton(tr("Apply now"), QMessageBox::AcceptRole);
    auto* afterReboot = dialog.addButton(tr("After reboot"), QMessageBox::ActionRole);
    dialog.addButton(QMessageBox::Cancel);
    dialog.setDefaultButton(qobject_cast<QPushButton*>(afterReboot));
    dialog.setEscapeButton(dialog.button(QMessageBox::Cancel));
    dialog.setWindowModality(Qt::ApplicationModal);
    dialog.exec();

    if (dialog.clickedButton() == applyNow)
    {
        return applyZramChanges(true);
    }
    if (dialog.clickedButton() == afterReboot)
    {
        return applyZramChanges(false);
    }

    setStatus(tr("ZRAM changes were left unapplied."), true);
    return true;
}

bool
N0ctOSSettingsViewStep::confirmDriverChoice(const QString& cardId, const QString& profileId)
{
    QVariantMap selectedCard;
    QString profileLabel = profileId == QStringLiteral("disabled")
        ? tr("Disable driver packages")
        : profileId;

    for (const QVariant& value : hardwareCards())
    {
        const QVariantMap card = value.toMap();
        if (card.value(QStringLiteral("id")).toString() != cardId)
        {
            continue;
        }

        selectedCard = card;
        for (const QVariant& optionValue : card.value(QStringLiteral("options")).toList())
        {
            const QVariantMap option = optionValue.toMap();
            if (option.value(QStringLiteral("id")).toString() == profileId)
            {
                profileLabel = option.value(QStringLiteral("label")).toString();
                break;
            }
        }
        break;
    }

    if (selectedCard.isEmpty())
    {
        setErrorMessage(tr("The selected hardware device is no longer available."));
        return false;
    }

    const QString device = selectedCard.value(QStringLiteral("vendor")).toString()
        + QStringLiteral(" · ")
        + selectedCard.value(QStringLiteral("product")).toString();

    QMessageBox warning(
        QMessageBox::Warning,
        tr("Driver change warning"),
        tr("Changing a kernel or graphics driver can interrupt the desktop, networking, or boot process."),
        QMessageBox::NoButton,
        QApplication::activeWindow());
    warning.setInformativeText(
        tr("Device: %1\nSelected action: %2\n\nOnly continue when this profile is intended for the detected hardware.")
            .arg(device, profileLabel));
    auto* continueButton = warning.addButton(tr("I understand, continue"), QMessageBox::AcceptRole);
    warning.addButton(QMessageBox::Cancel);
    warning.setDefaultButton(qobject_cast<QPushButton*>(warning.button(QMessageBox::Cancel)));
    warning.setWindowModality(Qt::ApplicationModal);
    warning.exec();
    if (warning.clickedButton() != continueButton)
    {
        return false;
    }

    QMessageBox confirm(
        QMessageBox::Question,
        tr("Confirm driver operation"),
        tr("Apply %1 for %2?").arg(profileLabel, device),
        QMessageBox::NoButton,
        QApplication::activeWindow());
    confirm.setInformativeText(m_mode == QStringLiteral("install")
        ? tr("This choice will be staged and applied to the target system during installation.")
        : tr("The corresponding N0ctOS add/remove patch files will be applied to this system."));
    auto* confirmButton = confirm.addButton(tr("Confirm change"), QMessageBox::AcceptRole);
    confirm.addButton(QMessageBox::Cancel);
    confirm.setDefaultButton(qobject_cast<QPushButton*>(confirm.button(QMessageBox::Cancel)));
    confirm.setWindowModality(Qt::ApplicationModal);
    confirm.exec();
    if (confirm.clickedButton() != confirmButton)
    {
        return false;
    }

    return applyDriverChoice(cardId, profileId);
}

bool
N0ctOSSettingsViewStep::applyZramChanges(bool applyNow)
{
    if (m_pageId != QStringLiteral("swap") || !m_ready || m_applying)
    {
        return false;
    }
    if (!zramHasChanges())
    {
        setStatus(tr("ZRAM settings are already up to date."), true);
        return true;
    }

    QJsonObject settingsTemplate = buildTemplate();
    QJsonObject system = settingsTemplate.value(QStringLiteral("system")).toObject();
    QJsonObject settings = system.value(QStringLiteral("settings")).toObject();
    QJsonObject zram = settings.value(QStringLiteral("zram")).toObject();
    zram.insert(QStringLiteral("_apply_now"), applyNow && m_mode == QStringLiteral("modify"));
    settings.insert(QStringLiteral("zram"), zram);
    system.insert(QStringLiteral("settings"), settings);
    settingsTemplate.insert(QStringLiteral("system"), system);

    if (m_mode == QStringLiteral("install"))
    {
        m_zramQueuedTemplate = settingsTemplate;
        m_zramApplyRequested = true;
        m_zramJobCreated = false;
        m_originalZramSettings = m_zramSettings;
        m_originalSelections.insert(QStringLiteral("zram"),
                                    m_selectedSelections.value(QStringLiteral("zram")));
        emit settingsChanged();
        setStatus(
            tr("ZRAM configuration is queued for the target system and will be written during installation."),
            true);
        return true;
    }

    return startBackgroundApply(settingsTemplate, tr("ZRAM configuration saved."));
}

bool
N0ctOSSettingsViewStep::zramEnabled() const
{
    return m_selectedSelections.value(QStringLiteral("zram")).contains(QStringLiteral("enabled"));
}

bool
N0ctOSSettingsViewStep::zramHasChanges() const
{
    return m_selectedSelections.value(QStringLiteral("zram"))
            != m_originalSelections.value(QStringLiteral("zram"))
        || m_zramSettings != m_originalZramSettings;
}

void
N0ctOSSettingsViewStep::setZramEnabled(bool enabled)
{
    QStringList selected = m_selectedSelections.value(QStringLiteral("zram"));
    if (enabled && !selected.contains(QStringLiteral("enabled")))
    {
        selected.append(QStringLiteral("enabled"));
    }
    else if (!enabled)
    {
        selected.removeAll(QStringLiteral("enabled"));
    }
    m_selectedSelections.insert(QStringLiteral("zram"), selected);
    saveZramGlobalStorage();
    emit settingsChanged();
}

void
N0ctOSSettingsViewStep::setZramPreset(const QString& preset)
{
    if (preset != QStringLiteral("recommended")
        && preset != QStringLiteral("low_cpu")
        && preset != QStringLiteral("more_compression")
        && preset != QStringLiteral("custom"))
    {
        return;
    }

    m_zramSettings.insert(QStringLiteral("preset"), preset);
    if (preset == QStringLiteral("recommended"))
    {
        m_zramSettings.insert(QStringLiteral("size_mode"), QStringLiteral("auto"));
        m_zramSettings.insert(QStringLiteral("size_percent"), 50);
        m_zramSettings.insert(QStringLiteral("size_mib"), 4096);
        m_zramSettings.insert(QStringLiteral("compression_algorithm"), QStringLiteral("auto"));
    }
    else if (preset == QStringLiteral("low_cpu"))
    {
        m_zramSettings.insert(QStringLiteral("size_mode"), QStringLiteral("auto"));
        m_zramSettings.insert(QStringLiteral("size_percent"), 50);
        m_zramSettings.insert(QStringLiteral("size_mib"), 4096);
        m_zramSettings.insert(QStringLiteral("compression_algorithm"), QStringLiteral("lz4"));
    }
    else if (preset == QStringLiteral("more_compression"))
    {
        m_zramSettings.insert(QStringLiteral("size_mode"), QStringLiteral("auto"));
        m_zramSettings.insert(QStringLiteral("size_percent"), 50);
        m_zramSettings.insert(QStringLiteral("size_mib"), 4096);
        m_zramSettings.insert(QStringLiteral("compression_algorithm"), QStringLiteral("zstd"));
    }
    saveZramGlobalStorage();
    emit settingsChanged();
}

void
N0ctOSSettingsViewStep::setZramCustomSize(const QString& mode, int percent, int mib)
{
    if (mode != QStringLiteral("auto")
        && mode != QStringLiteral("percent")
        && mode != QStringLiteral("fixed"))
    {
        return;
    }
    m_zramSettings.insert(QStringLiteral("preset"), QStringLiteral("custom"));
    m_zramSettings.insert(QStringLiteral("size_mode"), mode);
    m_zramSettings.insert(QStringLiteral("size_percent"), qBound(10, percent, 100));
    m_zramSettings.insert(QStringLiteral("size_mib"), qBound(256, mib, 65536));
    saveZramGlobalStorage();
    emit settingsChanged();
}

void
N0ctOSSettingsViewStep::setZramAlgorithm(const QString& algorithm)
{
    const QStringList allowed{
        QStringLiteral("auto"), QStringLiteral("lz4"), QStringLiteral("zstd"),
        QStringLiteral("lzo"), QStringLiteral("lzo-rle")
    };
    if (!allowed.contains(algorithm))
    {
        return;
    }
    m_zramSettings.insert(QStringLiteral("preset"), QStringLiteral("custom"));
    m_zramSettings.insert(QStringLiteral("compression_algorithm"), algorithm);
    saveZramGlobalStorage();
    emit settingsChanged();
}

void
N0ctOSSettingsViewStep::setZramSwapPriority(int priority)
{
    m_zramSettings.insert(QStringLiteral("swap_priority"), qBound(-1, priority, 32767));
    saveZramGlobalStorage();
    emit settingsChanged();
}

void
N0ctOSSettingsViewStep::refreshZramInventory()
{
    if (m_pageId == QStringLiteral("swap") && m_ready && !m_applying)
    {
        loadZramInventory(true);
    }
}

void
N0ctOSSettingsViewStep::setEnvironmentComponentSelected(
    const QString& profileId,
    const QString& componentId,
    bool selected)
{
    bool belongsToProfile = false;
    for (const QVariant& profileValue : m_environmentProfileRows)
    {
        const QVariantMap profile = profileValue.toMap();
        if (profile.value(QStringLiteral("id")).toString() != profileId)
        {
            continue;
        }
        for (const QVariant& groupValue : profile.value(QStringLiteral("groups")).toList())
        {
            const QVariantMap group = groupValue.toMap();
            for (const QVariant& component : group.value(QStringLiteral("components")).toList())
            {
                if (component.toString() == componentId)
                {
                    belongsToProfile = true;
                    break;
                }
            }
        }
        break;
    }
    if (!belongsToProfile)
    {
        return;
    }

    const QStringList current = m_selectedSelections.value(QStringLiteral("environments"));
    const bool alreadySelected = current.contains(componentId);
    for (const QVariant& domainValue : m_domainRows)
    {
        const QVariantMap domain = domainValue.toMap();
        if (domain.value(QStringLiteral("id")).toString() != QStringLiteral("environments"))
        {
            continue;
        }
        QVariantMap componentDefinition;
        const QVariantList options = domain.value(QStringLiteral("options")).toList();
        for (const QVariant& optionValue : options)
        {
            const QVariantMap option = optionValue.toMap();
            if (option.value(QStringLiteral("id")).toString() == componentId)
            {
                componentDefinition = option;
                break;
            }
        }
        if (componentDefinition.isEmpty())
        {
            return;
        }

        if (!selected)
        {
            const QString reference = QStringLiteral("environments.%1").arg(componentId);
            for (const QVariant& optionValue : options)
            {
                const QVariantMap other = optionValue.toMap();
                if (other.value(QStringLiteral("id")).toString() != componentId
                    && current.contains(other.value(QStringLiteral("id")).toString())
                    && other.value(QStringLiteral("requires")).toStringList().contains(reference))
                {
                    setStatus(
                        tr("This component is still required by %1.")
                            .arg(other.value(QStringLiteral("label")).toString().toHtmlEscaped()),
                        true);
                    emit settingsChanged();
                    return;
                }
            }
        }
        else if (!alreadySelected)
        {
            const QString sharedId = componentDefinition.value(QStringLiteral("sharedId")).toString();
            if (!sharedId.isEmpty())
            {
                for (const QVariant& optionValue : options)
                {
                    const QVariantMap other = optionValue.toMap();
                    const QString otherId = other.value(QStringLiteral("id")).toString();
                    if (otherId != componentId
                        && other.value(QStringLiteral("sharedId")).toString() == sharedId
                        && current.contains(otherId))
                    {
                        // Another profile already owns this shared resource.
                        return;
                    }
                }
            }
        }
        break;
    }
    setOptionSelected(QStringLiteral("environments"), componentId, selected);
}

void
N0ctOSSettingsViewStep::setEnvironmentSetting(
    const QString& profileId,
    const QString& settingId,
    const QVariant& value)
{
    QVariantMap definition;
    bool known = false;
    for (const QVariant& profileValue : m_environmentProfileRows)
    {
        const QVariantMap profile = profileValue.toMap();
        if (profile.value(QStringLiteral("id")).toString() != profileId)
        {
            continue;
        }
        for (const QVariant& settingValue : profile.value(QStringLiteral("settings")).toList())
        {
            const QVariantMap setting = settingValue.toMap();
            if (setting.value(QStringLiteral("id")).toString() == settingId)
            {
                definition = setting;
                known = true;
                break;
            }
        }
        break;
    }
    if (!known)
    {
        return;
    }

    QVariant normalized = value;
    const QString type = definition.value(QStringLiteral("type")).toString();
    if (type == QStringLiteral("boolean"))
    {
        if (!value.canConvert<bool>())
        {
            return;
        }
        normalized = value.toBool();
    }
    else if (type == QStringLiteral("choice"))
    {
        bool validChoice = false;
        for (const QVariant& optionValue : definition.value(QStringLiteral("options")).toList())
        {
            if (optionValue.toMap().value(QStringLiteral("id")).toString() == value.toString())
            {
                validChoice = true;
                break;
            }
        }
        if (!validChoice)
        {
            return;
        }
        normalized = value.toString();
    }
    else
    {
        return;
    }

    QVariantMap values = m_environmentSettings.value(profileId).toMap();
    const QVariant defaultValue = definition.value(QStringLiteral("default"));
    if (normalized == defaultValue)
    {
        values.remove(settingId);
    }
    else
    {
        values.insert(settingId, normalized);
    }
    if (values.isEmpty())
    {
        m_environmentSettings.remove(profileId);
    }
    else
    {
        m_environmentSettings.insert(profileId, values);
    }
    emit settingsChanged();
}

bool
N0ctOSSettingsViewStep::startBackgroundApply(
    const QJsonObject& settingsTemplate,
    const QString& successMessage)
{
    if (m_applyProcess || !m_ready)
    {
        return false;
    }

    m_applyTemporaryPath = QDir::temp().filePath(
        QStringLiteral("n0ct-setup-apply-%1.json")
            .arg(QUuid::createUuid().toString(QUuid::WithoutBraces)));
    QFile templateFile(m_applyTemporaryPath);
    if (!templateFile.open(QIODevice::WriteOnly | QIODevice::Truncate))
    {
        setErrorMessage(tr("Could not create the temporary apply template: %1").arg(templateFile.errorString()));
        setStatus(tr("Apply could not be started. Review the error above."), true);
        return false;
    }
    const QByteArray payload = QJsonDocument(settingsTemplate).toJson(QJsonDocument::Indented);
    if (templateFile.write(payload) != payload.size())
    {
        const QString detail = templateFile.errorString();
        templateFile.close();
        QFile::remove(m_applyTemporaryPath);
        m_applyTemporaryPath.clear();
        setErrorMessage(tr("Could not write the temporary apply template: %1").arg(detail));
        setStatus(tr("Apply could not be started. Review the error above."), true);
        return false;
    }
    templateFile.close();

    m_applyOutput.clear();
    m_applyError.clear();
    setErrorMessage(QString{});
    m_applySuccessMessage = successMessage;
    m_applying = true;
    setStatus(tr("Starting N0ctOS changes…"), false);

    auto* process = new QProcess(this);
    m_applyProcess = process;
    process->setProgram(m_setupExecutable);
    process->setArguments({QStringLiteral("apply"), m_applyTemporaryPath});
    process->setProcessChannelMode(QProcess::SeparateChannels);

    const auto updateProgressText = [this]()
    {
        QString output = QString::fromLocal8Bit(m_applyOutput + '\n' + m_applyError);
        output.remove(QRegularExpression(QStringLiteral("\\x1B\\[[0-9;]*[A-Za-z]")));
        const QStringList lines = output.split(
            QRegularExpression(QStringLiteral("[\\r\\n]+")), Qt::SkipEmptyParts);
        if (lines.isEmpty())
        {
            return;
        }

        const QString currentLine = lines.constLast().trimmed().left(160);
        if (!currentLine.isEmpty())
        {
            setStatus(tr("Applying · %1").arg(currentLine), false);
        }
    };

    connect(process, &QProcess::readyReadStandardOutput, this, [this, process, updateProgressText]()
    {
        m_applyOutput += process->readAllStandardOutput();
        updateProgressText();
    });
    connect(process, &QProcess::readyReadStandardError, this, [this, process, updateProgressText]()
    {
        m_applyError += process->readAllStandardError();
        updateProgressText();
    });
    connect(process, QOverload<int, QProcess::ExitStatus>::of(&QProcess::finished),
            this, [this, process](int exitCode, QProcess::ExitStatus exitStatus)
    {
        m_applyOutput += process->readAllStandardOutput();
        m_applyError += process->readAllStandardError();

        if (m_applyProcess != process)
        {
            process->deleteLater();
            return;
        }

        m_applyProcess = nullptr;
        QFile::remove(m_applyTemporaryPath);
        m_applyTemporaryPath.clear();
        m_applying = false;

        if (exitStatus == QProcess::NormalExit && exitCode == 0)
        {
            if (m_pageId == QStringLiteral("environments")
                || m_pageId == QStringLiteral("sessions")
                || m_pageId == QStringLiteral("swap"))
            {
                // Read committed system.json instead of assuming the requested
                // state was persisted. This refreshes selection and installed
                // status after both environment and session package changes.
                setStatus(tr("Changes applied. Refreshing installed state…"), false);
                runJsonCommandAsync(
                    {QStringLiteral("status"), QStringLiteral("--json")},
                    [this](bool statusOk, QJsonObject status, const QString& statusError)
                    {
                        if (!statusOk)
                        {
                            setStatus(
                                tr("Packages changed, but saved component state could not be refreshed: %1")
                                    .arg(statusError),
                                true);
                            return;
                        }

                        loadInstalledState(status);
                        emit settingsChanged();

                        if (m_pageId == QStringLiteral("swap"))
                        {
                            QString message = m_applySuccessMessage;
                            QJsonParseError parseError;
                            const QJsonDocument resultDocument = QJsonDocument::fromJson(
                                m_applyOutput, &parseError);
                            if (parseError.error == QJsonParseError::NoError
                                && resultDocument.isObject())
                            {
                                const QJsonObject runtime = resultDocument.object()
                                    .value(QStringLiteral("zram_runtime")).toObject();
                                if (runtime.value(QStringLiteral("runtime_applied")).toBool())
                                {
                                    message = tr("ZRAM configuration saved and applied to the running system.");
                                }
                                else if (runtime.value(QStringLiteral("reboot_required")).toBool())
                                {
                                    message = tr("ZRAM configuration saved. %1")
                                        .arg(runtime.value(QStringLiteral("reason")).toString());
                                }
                            }

                            runJsonCommandAsync(
                                {QStringLiteral("detect"), QStringLiteral("zram"), QStringLiteral("--json")},
                                [this, message](bool inventoryOk, QJsonObject inventory, const QString&)
                                {
                                    if (inventoryOk)
                                    {
                                        m_zramInventory = inventory.toVariantMap();
                                        emit inventoryChanged();
                                    }
                                    setErrorMessage(QString{});
                                    setStatus(message, true);
                                });
                        }
                        else
                        {
                            setErrorMessage(QString{});
                            setStatus(m_applySuccessMessage, true);
                        }
                    });
            }
            else
            {
                if (m_pageId == QStringLiteral("power"))
                {
                    m_originalPowerSettings = m_powerSettings;
                    m_powerProfileEdited = false;
                }
                emit settingsChanged();
                setStatus(m_applySuccessMessage, true);
            }
        }
        else
        {
            QString detail = QString::fromLocal8Bit(m_applyError).trimmed();
            if (detail.isEmpty())
            {
                detail = QString::fromLocal8Bit(m_applyOutput).trimmed();
            }
            if (detail.isEmpty())
            {
                detail = tr("n0ct-setup exited with status %1. Check the installer log for details.")
                    .arg(exitCode);
            }
            detail.remove(QRegularExpression(QStringLiteral("\\x1B\\[[0-9;]*[A-Za-z]")));
            detail = detail.trimmed().left(2400);
            setErrorMessage(detail);
            setStatus(m_pageId == QStringLiteral("swap")
                ? tr("ZRAM apply failed. Review the error above.")
                : tr("Changes were not saved. Review the error above."), true);
        }

        if (m_bulkApplyInProgress)
        {
            const bool succeeded = exitStatus == QProcess::NormalExit && exitCode == 0;
            m_bulkApplyInProgress = false;
            const QString message = succeeded
                ? m_applySuccessMessage
                : tr("The settings operation failed. Review the error shown on the page.");
            emit pendingApplyFinished(succeeded, message);
        }

        process->deleteLater();
    });
    connect(process, &QProcess::errorOccurred, this, [this, process](QProcess::ProcessError error)
    {
        if (error != QProcess::FailedToStart || m_applyProcess != process)
        {
            return;
        }

        const QString detail = process->errorString();
        m_applyProcess = nullptr;
        m_applying = false;
        QFile::remove(m_applyTemporaryPath);
        m_applyTemporaryPath.clear();
        setErrorMessage(tr("Could not start n0ct-setup: %1").arg(detail));
        setStatus(tr("Apply could not be started. Review the error above."), true);
        if (m_bulkApplyInProgress)
        {
            m_bulkApplyInProgress = false;
            emit pendingApplyFinished(false, detail);
        }
        process->deleteLater();
    });

    process->start();
    return true;
}

bool
N0ctOSSettingsViewStep::applyEnvironmentChanges()
{
    if (m_pageId != QStringLiteral("environments") || !m_ready)
    {
        return false;
    }

    const QJsonObject settingsTemplate = buildTemplate();
    const QJsonObject systemTemplate = settingsTemplate.value(QStringLiteral("system")).toObject();
    const bool hasSelectionChanges =
        !systemTemplate.value(QStringLiteral("add")).toObject().isEmpty()
        || !systemTemplate.value(QStringLiteral("remove")).toObject().isEmpty();
    const bool hasSettingsChanges =
        m_environmentSettings != m_originalEnvironmentSettings;
    if (!hasSelectionChanges && !hasSettingsChanges)
    {
        setStatus(tr("There are no environment changes to apply."), true);
        return true;
    }

    if (m_mode == QStringLiteral("install"))
    {
        // During a fresh install the target root is not mounted until the
        // Calamares execution phase. Apply therefore snapshots the requested
        // desired state now and attaches one target-aware job to this step.
        // A second Apply replaces the snapshot rather than queuing duplicates.
        m_environmentQueuedTemplate = settingsTemplate;
        m_environmentQueuedSelections = m_selectedSelections.value(QStringLiteral("environments"));
        m_queuedEnvironmentSettings = m_environmentSettings;
        m_environmentApplyRequested = true;
        m_environmentJobCreated = false;
        emit settingsChanged();
        setStatus(
            tr("Environment changes are queued for the target system and will be applied during installation."),
            true);
        return true;
    }

    return startBackgroundApply(
        settingsTemplate,
        tr("Environment configuration applied successfully."));
}

bool
N0ctOSSettingsViewStep::applySessionChanges()
{
    if (m_pageId != QStringLiteral("sessions") || !m_ready || m_applying)
    {
        return false;
    }
    if (!sessionHasChanges())
    {
        setStatus(tr("Session and greeter selections are already up to date."), true);
        return true;
    }

    const QJsonObject settingsTemplate = buildTemplate();
    if (m_mode == QStringLiteral("install"))
    {
        m_sessionsQueuedTemplate = settingsTemplate;
        for (const QString& domain : {
                 QStringLiteral("window_managers"),
                 QStringLiteral("desktop_environments"),
                 QStringLiteral("greeters")})
        {
            m_sessionsQueuedSelections.insert(domain, m_selectedSelections.value(domain));
        }
        m_queuedDefaultGreeter = m_defaultGreeter;
        m_sessionsApplyRequested = true;
        m_sessionsJobCreated = false;
        emit settingsChanged();
        setStatus(
            tr("Session and greeter changes are queued for the target system and will be applied during installation."),
            true);
        return true;
    }

    return startBackgroundApply(
        settingsTemplate,
        tr("Session and greeter configuration applied successfully."));
}

void
N0ctOSSettingsViewStep::setDefaultGreeter(const QString& greeter)
{
    if (greeter == m_defaultGreeter)
    {
        return;
    }

    if (!greeter.isEmpty())
    {
        bool installed = false;
        for (const QVariant& value : availableGreeters())
        {
            if (value.toMap().value(QStringLiteral("id")).toString() == greeter)
            {
                installed = true;
                break;
            }
        }
        if (!installed)
        {
            return;
        }
    }

    m_defaultGreeter = greeter;
    emit settingsChanged();
}

QVariantList
N0ctOSSettingsViewStep::kernels() const
{
    QVariantList result;
    for (const QVariant& rowValue : m_kernelRows)
    {
        QVariantMap row = rowValue.toMap();
        const QString id = row.value(QStringLiteral("id")).toString();
        row.insert(QStringLiteral("selected"), m_selectedKernels.contains(id));
        row.insert(QStringLiteral("headersSelected"), m_selectedHeaders.contains(id));
        result.append(row);
    }
    return result;
}

bool
N0ctOSSettingsViewStep::optionSelected(const QString& domain, const QString& option) const
{
    return m_selectedSelections.value(domain).contains(option);
}

void
N0ctOSSettingsViewStep::setOptionSelected(
    const QString& domain,
    const QString& option,
    bool selected)
{
    bool knownOption = false;
    QString selectionMode;
    for (const QVariant& domainValue : m_domainRows)
    {
        const QVariantMap definition = domainValue.toMap();
        if (definition.value(QStringLiteral("id")).toString() != domain)
        {
            continue;
        }
        selectionMode = definition.value(QStringLiteral("selection")).toString();
        for (const QVariant& optionValue : definition.value(QStringLiteral("options")).toList())
        {
            if (optionValue.toMap().value(QStringLiteral("id")).toString() == option)
            {
                knownOption = true;
                break;
            }
        }
        break;
    }

    if (!knownOption)
    {
        return;
    }

    QStringList values = m_selectedSelections.value(domain);
    if (selected)
    {
        if (selectionMode != QStringLiteral("multiple"))
        {
            values.clear();
        }
        if (!values.contains(option))
        {
            values.append(option);
        }
    }
    else
    {
        values.removeAll(option);
        if (domain == QStringLiteral("greeters") && m_defaultGreeter == option)
        {
            m_defaultGreeter.clear();
        }
    }

    m_selectedSelections.insert(domain, values);
    emit settingsChanged();
}

void
N0ctOSSettingsViewStep::setKernelSelected(const QString& kernel, bool selected)
{
    bool knownKernel = false;
    for (const QVariant& row : m_kernelRows)
    {
        if (row.toMap().value(QStringLiteral("id")).toString() == kernel)
        {
            knownKernel = true;
            break;
        }
    }
    if (!knownKernel)
    {
        return;
    }

    QStringList values = m_selectedKernels;
    if (selected && !values.contains(kernel))
    {
        values.append(kernel);
    }
    else if (!selected)
    {
        values.removeAll(kernel);
    }

    if (values.isEmpty() && m_customKernels.isEmpty())
    {
        // Re-emit the model so the QML CheckBox returns to the still-selected
        // state rather than remaining visually unchecked after this rejection.
        emit settingsChanged();
        setStatus(tr("At least one kernel must remain selected."), true);
        return;
    }

    m_selectedKernels = values;
    if (!selected)
    {
        m_selectedHeaders.removeAll(kernel);
    }
    emit settingsChanged();
    setStatus(tr("Kernel selection updated. Package changes require a published N0ctOS kernel patch mapping."), true);
}

void
N0ctOSSettingsViewStep::setKernelHeaders(const QString& kernel, bool enabled)
{
    if (!m_selectedKernels.contains(kernel))
    {
        return;
    }

    if (enabled && !m_selectedHeaders.contains(kernel))
    {
        m_selectedHeaders.append(kernel);
    }
    else if (!enabled)
    {
        m_selectedHeaders.removeAll(kernel);
    }
    emit settingsChanged();
}

void
N0ctOSSettingsViewStep::setProfile(const QString& profile)
{
    if (profile != QStringLiteral("recommended") && profile != QStringLiteral("advanced"))
    {
        return;
    }
    if (m_profile != profile || (profile == QStringLiteral("recommended")
                                 && m_hardwareMode != QStringLiteral("auto")))
    {
        m_profile = profile;
        if (m_profile == QStringLiteral("recommended"))
        {
            m_hardwareMode = QStringLiteral("auto");
        }
        emit settingsChanged();
    }
}

bool
N0ctOSSettingsViewStep::applyDriverChoice(const QString& cardId, const QString& profileId)
{
    if (m_pageId != QStringLiteral("drivers") || !m_ready || m_applying
        || cardId.isEmpty() || profileId.isEmpty())
    {
        return false;
    }

    QVariantMap selectedCard;
    for (const QVariant& value : hardwareCards())
    {
        const QVariantMap card = value.toMap();
        if (card.value(QStringLiteral("id")).toString() == cardId)
        {
            selectedCard = card;
            break;
        }
    }
    if (selectedCard.isEmpty())
    {
        setErrorMessage(tr("The selected hardware device is no longer available."));
        return false;
    }

    bool validChoice = profileId == QStringLiteral("disabled")
        && selectedCard.value(QStringLiteral("canDisable")).toBool();
    for (const QVariant& optionValue : selectedCard.value(QStringLiteral("options")).toList())
    {
        if (optionValue.toMap().value(QStringLiteral("id")).toString() == profileId)
        {
            validChoice = true;
            break;
        }
    }
    if (!validChoice)
    {
        setErrorMessage(tr("That driver profile is not compatible with the detected hardware."));
        return false;
    }

    if (m_mode == QStringLiteral("install"))
    {
        auto* queue = Calamares::JobQueue::instance();
        auto* storage = queue ? queue->globalStorage() : nullptr;
        if (!storage)
        {
            setErrorMessage(tr("Could not stage the driver selection for installation."));
            return false;
        }
        if (m_driverSelections.value(cardId).toString() == profileId)
        {
            setStatus(tr("That driver choice is already selected."), true);
            return true;
        }
        m_driverSelections.insert(cardId, profileId);
        storage->insert(QStringLiteral("n0ctos.driverProfiles"), m_driverSelections);
        emit inventoryChanged();
        emit settingsChanged();
        setStatus(tr("Driver choice queued for the target system."), true);
        return true;
    }

    setErrorMessage(QString{});
    setStatus(tr("Applying the selected driver profile…"), false);
    runJsonCommandAsync(
        {QStringLiteral("driver"), QStringLiteral("set"), cardId, profileId, QStringLiteral("--json")},
        [this, cardId, profileId](bool success, QJsonObject result, const QString& error)
        {
            if (!success)
            {
                setErrorMessage(error);
                setStatus(tr("Driver change failed."), true);
                return;
            }
            const bool changed = result.value(QStringLiteral("changed")).toBool();
            setStatus(
                changed
                    ? tr("Driver profile applied successfully.")
                    : tr("The selected driver profile is already active."),
                true);
            loadHardwareData();
        });
    return true;
}

bool
N0ctOSSettingsViewStep::updateDriver(const QString& cardId)
{
    if (m_pageId != QStringLiteral("drivers") || m_mode != QStringLiteral("modify")
        || !m_ready || m_driverUpdateProcess)
    {
        return false;
    }

    QStringList packages;
    for (const QVariant& value : hardwareCards())
    {
        const QVariantMap card = value.toMap();
        if (card.value(QStringLiteral("id")).toString() != cardId)
        {
            continue;
        }
        for (const QVariant& package : card.value(QStringLiteral("updatePackages")).toList())
        {
            const QString name = package.toString();
            static const QRegularExpression safePackage(
                QStringLiteral("^[A-Za-z0-9@._+-]+$"));
            if (safePackage.match(name).hasMatch() && !packages.contains(name))
            {
                packages.append(name);
            }
        }
        break;
    }

    if (packages.isEmpty())
    {
        setStatus(tr("No installed driver packages are available to update for this device."), true);
        return false;
    }

    m_driverUpdateQueue = packages;
    setErrorMessage(QString{});
    setStatus(tr("Updating driver packages in the background…"), false);
    runNextDriverUpdate();
    return true;
}

void
N0ctOSSettingsViewStep::runNextDriverUpdate()
{
    if (m_driverUpdateProcess)
    {
        return;
    }
    if (m_driverUpdateQueue.isEmpty())
    {
        setStatus(tr("Driver package updates completed."), true);
        loadHardwareData();
        return;
    }

    const QString package = m_driverUpdateQueue.takeFirst();
    auto* process = new QProcess(this);
    m_driverUpdateProcess = process;
    process->setProgram(QStringLiteral("n0ct-pkg"));
    process->setArguments({QStringLiteral("update"), package});

    connect(process, &QProcess::finished, this,
            [this, process, package](int exitCode, QProcess::ExitStatus exitStatus)
    {
        if (m_driverUpdateProcess != process)
        {
            process->deleteLater();
            return;
        }

        const QString error = QString::fromLocal8Bit(
            process->readAllStandardError()).trimmed();
        m_driverUpdateProcess = nullptr;
        process->deleteLater();

        if (exitStatus != QProcess::NormalExit || exitCode != 0)
        {
            m_driverUpdateQueue.clear();
            setErrorMessage(error.isEmpty()
                ? tr("n0ct-pkg could not update %1.").arg(package)
                : error);
            setStatus(tr("Driver package update failed."), true);
            return;
        }

        runNextDriverUpdate();
    });

    connect(process, &QProcess::errorOccurred, this,
            [this, process, package](QProcess::ProcessError error)
    {
        if (error != QProcess::FailedToStart || m_driverUpdateProcess != process)
        {
            return;
        }
        m_driverUpdateProcess = nullptr;
        m_driverUpdateQueue.clear();
        setErrorMessage(tr("Could not start n0ct-pkg: %1").arg(process->errorString()));
        setStatus(tr("Driver package update failed."), true);
        process->deleteLater();
    });

    process->start();
}

void
N0ctOSSettingsViewStep::setHardwareMode(const QString& mode)
{
    if (mode != QStringLiteral("auto") && mode != QStringLiteral("manual"))
    {
        return;
    }
    if (m_hardwareMode != mode)
    {
        m_hardwareMode = mode;
        emit settingsChanged();
    }

    // All settings pages are separate Calamares instances. Carry the Drivers
    // selection through GlobalStorage so the final Advanced apply job writes
    // it once, alongside the other system settings.
    if (auto* queue = Calamares::JobQueue::instance())
    {
        if (auto* storage = queue->globalStorage())
        {
            storage->insert(QStringLiteral("n0ctos.hardwareMode"), mode);
        }
    }
}

QJsonObject
N0ctOSSettingsViewStep::buildTemplate() const
{
    QJsonObject add;
    QJsonObject remove;

    for (auto it = m_selectedSelections.cbegin(); it != m_selectedSelections.cend(); ++it)
    {
        const QString domain = it.key();
        const bool sessionDomain = domain == QStringLiteral("window_managers")
            || domain == QStringLiteral("desktop_environments")
            || domain == QStringLiteral("greeters");
        if ((m_pageId == QStringLiteral("updates") && domain != QStringLiteral("automatic_updates"))
            || (m_pageId == QStringLiteral("environments") && domain != QStringLiteral("environments"))
            || (m_pageId == QStringLiteral("sessions") && !sessionDomain)
            || (m_pageId == QStringLiteral("swap") && domain != QStringLiteral("zram"))
            || (m_pageId == QStringLiteral("advanced")
                && (domain == QStringLiteral("automatic_updates")
                    || domain == QStringLiteral("environments")
                    || domain == QStringLiteral("zram")
                    || sessionDomain)))
        {
            continue;
        }

        QStringList knownOptions;
        for (const QVariant& domainValue : m_domainRows)
        {
            const QVariantMap definition = domainValue.toMap();
            if (definition.value(QStringLiteral("id")).toString() != domain)
            {
                continue;
            }
            for (const QVariant& optionValue : definition.value(QStringLiteral("options")).toList())
            {
                knownOptions.append(optionValue.toMap().value(QStringLiteral("id")).toString());
            }
            break;
        }

        QStringList toAdd;
        QStringList toRemove;
        for (const QString& value : it.value())
        {
            if (knownOptions.contains(value) && !m_originalSelections.value(domain).contains(value))
            {
                toAdd.append(value);
            }
        }
        for (const QString& value : m_originalSelections.value(domain))
        {
            if (knownOptions.contains(value) && !it.value().contains(value))
            {
                toRemove.append(value);
            }
        }
        if (!toAdd.isEmpty())
        {
            add.insert(domain, QJsonArray::fromStringList(toAdd));
        }
        if (!toRemove.isEmpty())
        {
            remove.insert(domain, QJsonArray::fromStringList(toRemove));
        }
    }

    QJsonObject settings;
    if (m_pageId == QStringLiteral("environments")
        && m_environmentSettings != m_originalEnvironmentSettings)
    {
        settings.insert(
            QStringLiteral("environments"),
            QJsonObject::fromVariantMap(m_environmentSettings));
    }
    if (m_pageId == QStringLiteral("power") && powerHasChanges())
    {
        settings.insert(QStringLiteral("power"), QJsonObject::fromVariantMap(m_powerSettings));
    }
    if (m_pageId == QStringLiteral("swap")
        && (zramHasChanges() || m_mode == QStringLiteral("install")))
    {
        settings.insert(QStringLiteral("zram"), QJsonObject::fromVariantMap(m_zramSettings));
    }
    if (m_pageId == QStringLiteral("sessions") && m_defaultGreeter != m_originalDefaultGreeter)
    {
        settings.insert(QStringLiteral("sessions"), QJsonObject{
            {QStringLiteral("default_greeter"), m_defaultGreeter}
        });
    }
    if (m_pageId == QStringLiteral("advanced"))
    {
        QJsonObject kernels;
        // In Modify mode, an unavailable kernel inventory must not overwrite
        // saved intent with empty selections.
        if (m_mode == QStringLiteral("install") || m_kernelInventoryLoaded || m_hasSavedKernelSelection)
        {
            kernels.insert(QStringLiteral("selected"), QJsonArray::fromStringList(m_selectedKernels));
        }
        if (m_mode == QStringLiteral("install") || m_kernelInventoryLoaded || m_hasSavedHeaderSelection)
        {
            kernels.insert(QStringLiteral("headers"), QJsonArray::fromStringList(m_selectedHeaders));
        }

        QJsonObject setup;
        setup.insert(QStringLiteral("profile"), m_profile);
        QString effectiveHardwareMode = m_hardwareMode;
        if (auto* queue = Calamares::JobQueue::instance())
        {
            if (auto* storage = queue->globalStorage())
            {
                const QString storedMode = storage->value(QStringLiteral("n0ctos.hardwareMode")).toString();
                if (storedMode == QStringLiteral("auto") || storedMode == QStringLiteral("manual"))
                {
                    effectiveHardwareMode = storedMode;
                }
            }
        }
        setup.insert(QStringLiteral("hardware"), QJsonObject{
            {QStringLiteral("mode"), effectiveHardwareMode}
        });
        if (!kernels.isEmpty())
        {
            setup.insert(QStringLiteral("kernels"), kernels);
        }
        settings.insert(QStringLiteral("setup"), setup);

        if (m_mode == QStringLiteral("install"))
        {
            auto* queue = Calamares::JobQueue::instance();
            auto* storage = queue ? queue->globalStorage() : nullptr;
            const QVariantMap queuedDrivers = storage
                ? storage->value(QStringLiteral("n0ctos.driverProfiles")).toMap()
                : QVariantMap{};
            if (!queuedDrivers.isEmpty())
            {
                settings.insert(
                    QStringLiteral("drivers"),
                    QJsonObject::fromVariantMap(queuedDrivers));
            }
        }
    }

    QJsonObject system;
    system.insert(QStringLiteral("add"), add);
    system.insert(QStringLiteral("remove"), remove);
    if (!settings.isEmpty())
    {
        system.insert(QStringLiteral("settings"), settings);
    }

    return QJsonObject{
        {QStringLiteral("schema_version"), 1},
        {QStringLiteral("system"), system}
    };
}

void
N0ctOSSettingsViewStep::setStatus(const QString& message, bool ready)
{
    if (m_statusMessage != message)
    {
        m_statusMessage = message;
        emit statusChanged();
    }
    if (m_ready != ready)
    {
        m_ready = ready;
        emit statusChanged();
        emit nextStatusChanged(ready);
    }
}

void
N0ctOSSettingsViewStep::setErrorMessage(const QString& message)
{
    if (m_errorMessage != message)
    {
        m_errorMessage = message;
        emit statusChanged();
    }
}

CALAMARES_PLUGIN_FACTORY_DEFINITION(
    N0ctOSSettingsViewStepFactory,
    registerPlugin<N0ctOSSettingsViewStep>();
)
