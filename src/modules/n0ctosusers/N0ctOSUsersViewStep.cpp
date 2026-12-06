/* === This file is part of N0ctOS - <https://n0ctaneteam.github.io> ===
 *
 *   SPDX-License-Identifier: GPL-3.0-or-later
 *
 */

#include "N0ctOSUsersViewStep.h"

#include "Job.h"
#include "GlobalStorage.h"
#include "JobQueue.h"
#include "Settings.h"
#include "utils/System.h"
#include "utils/Variant.h"

#include <QCoreApplication>
#include <QDebug>
#include <QDir>
#include <QFile>
#include <QFileInfo>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QProcess>
#include <QRegularExpression>
#include <QSettings>
#include <QStandardPaths>
#include <QTemporaryFile>
#include <QUuid>

#include <pwd.h>
#include <sys/types.h>
#include <unistd.h>
#include <algorithm>
#include <utility>
#include <chrono>

namespace
{
struct MimeChoice
{
    const char* type;
    const char* label;
};

const MimeChoice MIME_CHOICES[] = {
    { "x-scheme-handler/http", "Web links (HTTP)" },
    { "x-scheme-handler/https", "Secure web links (HTTPS)" },
    { "x-scheme-handler/mailto", "Email links" },
    { "text/html", "HTML documents" },
    { "application/pdf", "PDF documents" },
    { "image/png", "PNG images" },
    { "image/jpeg", "JPEG images" },
    { "video/mp4", "MP4 videos" },
    { "audio/mpeg", "MP3 audio" },
    { "x-scheme-handler/n0ctos-package-manager", "Package manager" }
};

const QRegularExpression DESKTOP_ID_RX(
    QStringLiteral("^[A-Za-z0-9_.+-]+\\.desktop$"));

// The settings UI itself is elevated for administrator/installer flows. A GUI
// application must not inherit that root identity: GTK, D-Bus and Polkit need
// the original desktop user's session and runtime directory.
bool
startInDesktopSession(
    const QString& executable,
    const QStringList& arguments,
    QString* error = nullptr)
{
    if (::geteuid() != 0)
    {
        if (QProcess::startDetached(executable, arguments))
        {
            return true;
        }
        if (error)
        {
            *error = QObject::tr("The application process could not be started.");
        }
        return false;
    }

    bool uidOk = false;
    const uint desktopUid = qEnvironmentVariable("PKEXEC_UID").toUInt(&uidOk);
    if (!uidOk || desktopUid == 0)
    {
        if (error)
        {
            *error = QObject::tr("The original desktop account could not be identified (PKEXEC_UID is missing).");
        }
        return false;
    }

    const struct passwd* account = getpwuid(static_cast<uid_t>(desktopUid));
    if (!account || !account->pw_name || !account->pw_dir)
    {
        if (error)
        {
            *error = QObject::tr("The original desktop account is no longer available.");
        }
        return false;
    }

    const QString runuser = QStandardPaths::findExecutable(QStringLiteral("runuser"));
    if (runuser.isEmpty())
    {
        if (error)
        {
            *error = QObject::tr("The runuser utility is required to launch desktop applications safely.");
        }
        return false;
    }

    const QString username = QString::fromLocal8Bit(account->pw_name);
    const QString home = QString::fromLocal8Bit(account->pw_dir);
    const QString runtimeDirectory = QStringLiteral("/run/user/%1").arg(desktopUid);

    QStringList launchArguments{
        QStringLiteral("--user"), username,
        QStringLiteral("--"),
        QStringLiteral("/usr/bin/env"),
        QStringLiteral("HOME=") + home,
        QStringLiteral("USER=") + username,
        QStringLiteral("LOGNAME=") + username,
        QStringLiteral("PATH=/usr/local/bin:/usr/bin:/bin"),
        QStringLiteral("GDK_BACKEND=x11"),
        QStringLiteral("QT_QPA_PLATFORM=xcb"),
        QStringLiteral("XDG_SESSION_TYPE=x11")
    };

    const QString display = qEnvironmentVariable("DISPLAY");
    if (!display.isEmpty())
    {
        launchArguments.append(QStringLiteral("DISPLAY=") + display);
    }
    const QString authority = qEnvironmentVariable("XAUTHORITY");
    if (!authority.isEmpty())
    {
        launchArguments.append(QStringLiteral("XAUTHORITY=") + authority);
    }

    if (QFileInfo::exists(runtimeDirectory))
    {
        launchArguments.append(QStringLiteral("XDG_RUNTIME_DIR=") + runtimeDirectory);
        const QString sessionBus = runtimeDirectory + QStringLiteral("/bus");
        if (QFileInfo::exists(sessionBus))
        {
            launchArguments.append(
                QStringLiteral("DBUS_SESSION_BUS_ADDRESS=unix:path=") + sessionBus);
        }
    }

    launchArguments.append(executable);
    launchArguments.append(arguments);

    if (QProcess::startDetached(runuser, launchArguments))
    {
        return true;
    }
    if (error)
    {
        *error = QObject::tr("Could not launch the application inside the original desktop session.");
    }
    return false;
}

class N0ctOSPreferencesJob final : public Calamares::Job
{
public:
    N0ctOSPreferencesJob(
        QString executable,
        int targetUid,
        QVariantMap changes,
        bool installTarget = false,
        QString installUsername = QString())
        : m_executable(std::move(executable))
        , m_targetUid(targetUid)
        , m_changes(std::move(changes))
        , m_installTarget(installTarget)
        , m_installUsername(std::move(installUsername))
    {
    }

    QString prettyName() const override
    {
        return QCoreApplication::translate("N0ctOSPreferencesJob", "Apply N0ctOS application defaults");
    }

    QString prettyDescription() const override
    {
        return QCoreApplication::translate(
            "N0ctOSPreferencesJob", "Update the selected account's XDG default applications.");
    }

    QString prettyStatusMessage() const override
    {
        return QCoreApplication::translate(
            "N0ctOSPreferencesJob", "Applying application defaults…");
    }

    Calamares::JobResult exec() override
    {
        if (m_changes.isEmpty())
        {
            return Calamares::JobResult::ok();
        }

        QJsonObject xdgDefaults;
        for (auto it = m_changes.cbegin(); it != m_changes.cend(); ++it)
        {
            if (!it.value().isValid() || it.value().isNull() || it.value().toString().isEmpty())
            {
                xdgDefaults.insert(it.key(), QJsonValue::Null);
            }
            else
            {
                xdgDefaults.insert(it.key(), it.value().toString());
            }
        }

        // The temporary template contains preference data only. The target UID
        // is passed as a process argument and is never written into this file.
        const QJsonObject preferences{
            {QStringLiteral("xdg_defaults"), xdgDefaults},
            {QStringLiteral("keybindings"), QJsonObject{}}
        };
        const QJsonObject templateObject{
            {QStringLiteral("schema_version"), 1},
            {QStringLiteral("system"), QJsonObject{}},
            {QStringLiteral("preferences"), preferences}
        };

        if (m_installTarget)
        {
            Calamares::System* system = Calamares::System::instance();
            if (!system || m_installUsername.trimmed().isEmpty())
            {
                return Calamares::JobResult::error(
                    QCoreApplication::translate(
                        "N0ctOSPreferencesJob", "Could not resolve the new account for application defaults."),
                    QCoreApplication::translate(
                        "N0ctOSPreferencesJob", "Complete the Accounts page before applying application defaults."));
            }

            const auto userResult = system->targetEnvCommand(
                {QStringLiteral("id"), QStringLiteral("-u"), m_installUsername},
                QString(), QString(), std::chrono::seconds(10));
            bool uidOk = false;
            const QString uidText = userResult.getOutput().trimmed();
            const qulonglong targetUid = uidText.toULongLong(&uidOk);
            if (userResult.getExitCode() != 0 || !uidOk || targetUid == 0)
            {
                return Calamares::JobResult::error(
                    QCoreApplication::translate(
                        "N0ctOSPreferencesJob", "Could not resolve the new account in the target system."),
                    userResult.getOutput().trimmed());
            }

            const QString targetTemplatePath = QStringLiteral("/tmp/n0ct-setup-apps-%1.json")
                .arg(QUuid::createUuid().toString(QUuid::WithoutBraces));
            const QByteArray targetPayload = QJsonDocument(templateObject).toJson(QJsonDocument::Compact);
            if (!system->createTargetParentDirs(targetTemplatePath))
            {
                return Calamares::JobResult::error(
                    QCoreApplication::translate(
                        "N0ctOSPreferencesJob", "Could not prepare the target application-defaults file."),
                    targetTemplatePath);
            }
            const auto created = system->createTargetFile(
                targetTemplatePath, targetPayload, Calamares::System::WriteMode::Overwrite);
            if (!created)
            {
                return Calamares::JobResult::error(
                    QCoreApplication::translate(
                        "N0ctOSPreferencesJob", "Could not write the target application-defaults file."),
                    targetTemplatePath);
            }

            const QStringList command{
                QStringLiteral("env"),
                QStringLiteral("-u"), QStringLiteral("PKEXEC_UID"),
                QStringLiteral("-u"), QStringLiteral("SUDO_UID"),
                m_executable,
                QStringLiteral("apply"),
                targetTemplatePath,
                QStringLiteral("--target-uid"),
                QString::number(targetUid)
            };
            const auto result = system->targetEnvCommand(
                command, QString(), QString(), std::chrono::seconds(600));
            system->removeTargetFile(targetTemplatePath);

            if (result.getExitCode() != 0)
            {
                return result.explainProcess(command, std::chrono::seconds(600));
            }
            return Calamares::JobResult::ok();
        }

        QTemporaryFile temporary;
        if (!temporary.open())
        {
            return Calamares::JobResult::error(
                QCoreApplication::translate(
                    "N0ctOSPreferencesJob", "Could not create a temporary preferences template."),
                temporary.errorString());
        }

        const QByteArray payload = QJsonDocument(templateObject).toJson(QJsonDocument::Compact);
        if (temporary.write(payload) != payload.size() || !temporary.flush())
        {
            return Calamares::JobResult::error(
                QCoreApplication::translate(
                    "N0ctOSPreferencesJob", "Could not write the temporary preferences template."),
                temporary.errorString());
        }

        const QString templatePath = temporary.fileName();
        temporary.close();

        QProcess process;
        process.setProgram(m_executable);
        process.setArguments({
            QStringLiteral("apply"),
            templatePath,
            QStringLiteral("--target-uid"),
            QString::number(m_targetUid)
        });
        process.start();

        if (!process.waitForStarted(3000))
        {
            return Calamares::JobResult::error(
                QCoreApplication::translate("N0ctOSPreferencesJob", "Could not start n0ct-setup."),
                process.errorString());
        }

        if (!process.waitForFinished(30000))
        {
            process.kill();
            process.waitForFinished();
            return Calamares::JobResult::error(
                QCoreApplication::translate(
                    "N0ctOSPreferencesJob", "n0ct-setup timed out while saving account preferences."),
                process.errorString());
        }

        if (process.exitStatus() != QProcess::NormalExit || process.exitCode() != 0)
        {
            QString details = QString::fromLocal8Bit(process.readAllStandardError()).trimmed();
            if (details.isEmpty())
            {
                details = QCoreApplication::translate(
                    "N0ctOSPreferencesJob", "n0ct-setup exited with status %1.")
                              .arg(process.exitCode());
            }
            return Calamares::JobResult::error(
                QCoreApplication::translate(
                    "N0ctOSPreferencesJob", "Could not apply the selected account's preferences."),
                details);
        }

        return Calamares::JobResult::ok();
    }

private:
    QString m_executable;
    int m_targetUid;
    QVariantMap m_changes;
    bool m_installTarget = false;
    QString m_installUsername;
};

class N0ctOSCreateUserJob final : public Calamares::Job
{
public:
    ~N0ctOSCreateUserJob() override
    {
        m_password.fill(QChar(0));
    }

    N0ctOSCreateUserJob(
        QString executable,
        QString username,
        QString fullName,
        QString shell,
        QString password,
        bool administrator,
        bool installTarget
    )
        : m_executable(std::move(executable))
        , m_username(std::move(username))
        , m_fullName(std::move(fullName))
        , m_shell(std::move(shell))
        , m_password(std::move(password))
        , m_administrator(administrator)
        , m_installTarget(installTarget)
    {
    }

    QString prettyName() const override
    {
        return QCoreApplication::translate("N0ctOSCreateUserJob", "Create local user account");
    }

    QString prettyDescription() const override
    {
        return QCoreApplication::translate(
            "N0ctOSCreateUserJob", "Create the requested local account and configure its password.");
    }

    QString prettyStatusMessage() const override
    {
        return QCoreApplication::translate("N0ctOSCreateUserJob", "Creating local user account…");
    }

    Calamares::JobResult exec() override
    {
        Calamares::System* system = Calamares::System::instance();
        if (!system)
        {
            m_password.fill(QChar(0));
            return Calamares::JobResult::error(
                QCoreApplication::translate("N0ctOSCreateUserJob", "Calamares system context is unavailable."));
        }

        QStringList command;
        if (m_installTarget)
        {
            // The account must be created in the destination, not in the live
            // ISO. Clear the live session's identity markers so the target
            // backend correctly recognizes this as its privileged installer.
            command = {
                QStringLiteral("env"),
                QStringLiteral("-u"), QStringLiteral("PKEXEC_UID"),
                QStringLiteral("-u"), QStringLiteral("SUDO_UID"),
                m_executable
            };
        }
        else
        {
            command = {m_executable};
        }

        command.append({
            QStringLiteral("user-create"),
            QStringLiteral("--username"), m_username,
            QStringLiteral("--full-name"), m_fullName,
            QStringLiteral("--shell"), m_shell,
            QStringLiteral("--json")
        });
        if (m_administrator)
        {
            command.append(QStringLiteral("--administrator"));
        }

        QString secret = m_password;
        m_password.fill(QChar(0));
        const auto result = system->targetEnvCommand(
            command,
            QString(),
            secret + QLatin1Char('\n'),
            std::chrono::seconds(30));
        secret.fill(QChar(0));

        if (result.getExitCode() != 0)
        {
            return Calamares::JobResult::error(
                QCoreApplication::translate("N0ctOSCreateUserJob", "Could not create the local account."),
                result.getOutput().trimmed());
        }

        QJsonParseError parseError;
        const QJsonDocument output = QJsonDocument::fromJson(result.getOutput().toUtf8(), &parseError);
        if (parseError.error != QJsonParseError::NoError || !output.isObject()
            || !output.object().value(QStringLiteral("created")).toBool()
            || output.object().value(QStringLiteral("username")).toString() != m_username)
        {
            return Calamares::JobResult::error(
                QCoreApplication::translate(
                    "N0ctOSCreateUserJob", "n0ct-setup returned an invalid account-creation result."),
                parseError.errorString());
        }

        if (m_installTarget)
        {
            const QString hostName = QStringLiteral("n0ctos-%1").arg(m_username);
            const QByteArray hostNameData = (hostName + QLatin1Char('\n')).toUtf8();
            const auto hostnameFile = system->createTargetFile(
                QStringLiteral("/etc/hostname"),
                hostNameData,
                Calamares::System::WriteMode::Overwrite);
            if (!hostnameFile)
            {
                return Calamares::JobResult::error(
                    QCoreApplication::translate("N0ctOSCreateUserJob", "Could not write the target hostname."),
                    QStringLiteral("/etc/hostname"));
            }

            const QString hostsData = QStringLiteral(
                "# Standard host addresses\n"
                "127.0.0.1  localhost\n"
                "::1        localhost ip6-localhost ip6-loopback\n"
                "ff02::1    ip6-allnodes\n"
                "ff02::2    ip6-allrouters\n"
                "# This host address\n"
                "127.0.1.1  %1\n").arg(hostName);
            const auto hostsFile = system->createTargetFile(
                QStringLiteral("/etc/hosts"),
                hostsData.toUtf8(),
                Calamares::System::WriteMode::Overwrite);
            if (!hostsFile)
            {
                return Calamares::JobResult::error(
                    QCoreApplication::translate("N0ctOSCreateUserJob", "Could not write the target hosts file."),
                    QStringLiteral("/etc/hosts"));
            }

            if (auto* queue = Calamares::JobQueue::instance())
            {
                if (auto* storage = queue->globalStorage())
                {
                    storage->insert(QStringLiteral("username"), m_username);
                    storage->insert(QStringLiteral("fullname"), m_fullName);
                    storage->insert(QStringLiteral("userShell"), m_shell);
                    storage->insert(QStringLiteral("hostname"), hostName);
                    if (m_administrator)
                    {
                        storage->insert(QStringLiteral("sudoersGroup"), QStringLiteral("wheel"));
                    }
                }
            }
        }

        return Calamares::JobResult::ok();
    }

private:
    QString m_executable;
    QString m_username;
    QString m_fullName;
    QString m_shell;
    QString m_password;
    bool m_administrator;
    bool m_installTarget = false;
};
} // namespace

CALAMARES_PLUGIN_FACTORY_DEFINITION(
    N0ctOSUsersViewStepFactory,
    registerPlugin<N0ctOSUsersViewStep>();
)

N0ctOSUsersViewStep::N0ctOSUsersViewStep(QObject* parent)
    : Calamares::QmlViewStep(parent)
    , m_setupExecutable(QStandardPaths::findExecutable(QStringLiteral("n0ct-setup")))
{
    const auto* settings = Calamares::Settings::instance();
    m_installMode = settings && !settings->isSetupMode();
    if (m_setupExecutable.isEmpty())
    {
        m_setupExecutable = QStringLiteral("/usr/bin/n0ct-setup");
    }
}

N0ctOSUsersViewStep::~N0ctOSUsersViewStep()
{
    m_pendingPassword.fill(QChar(0));
    if (m_preferencesProcess && m_preferencesProcess->state() != QProcess::NotRunning)
    {
        m_preferencesProcess->kill();
        m_preferencesProcess->waitForFinished(1000);
    }
    QFile::remove(m_preferencesTemporaryPath);
}

QString
N0ctOSUsersViewStep::pageTitle() const
{
    return m_pageId == QStringLiteral("accounts") ? tr("Accounts") : tr("Apps");
}

QString
N0ctOSUsersViewStep::pageSubtitle() const
{
    if (m_pageId == QStringLiteral("accounts"))
    {
        return m_installMode
            ? tr("Create the primary account for your new N0ctOS installation.")
            : tr("Create accounts, update account details and manage administrator access.");
    }
    return tr("Choose default applications and open the N0ctOS app manager.");
}

QString
N0ctOSUsersViewStep::pageIcon() const
{
    return m_pageId == QStringLiteral("accounts")
        ? QStringLiteral("♙")
        : QStringLiteral("▦");
}

QString
N0ctOSUsersViewStep::prettyName() const
{
    return pageTitle();
}

QString
N0ctOSUsersViewStep::prettyStatus() const
{
    QStringList pending;

    for (auto accountChanges = m_changesByUid.cbegin();
         accountChanges != m_changesByUid.cend(); ++accountChanges)
    {
        QString accountLabel = m_installMode ? m_installUsername : tr("Selected account");
        for (const QVariant& row : m_accounts)
        {
            const QVariantMap account = row.toMap();
            if (account.value(QStringLiteral("uid")).toInt() == accountChanges.key())
            {
                accountLabel = account.value(QStringLiteral("label")).toString();
                if (accountLabel.isEmpty())
                {
                    accountLabel = account.value(QStringLiteral("full_name")).toString();
                }
                if (accountLabel.isEmpty())
                {
                    accountLabel = account.value(QStringLiteral("username")).toString();
                }
                break;
            }
        }

        for (auto change = accountChanges->cbegin(); change != accountChanges->cend(); ++change)
        {
            QString mimeLabel = change.key();
            for (const MimeChoice& choice : MIME_CHOICES)
            {
                if (mimeLabel == QString::fromLatin1(choice.type))
                {
                    mimeLabel = tr(choice.label);
                    break;
                }
            }

            const QString value = !change.value().isValid()
                    || change.value().isNull()
                    || change.value().toString().isEmpty()
                ? tr("Use the system default")
                : change.value().toString();

            pending.append(tr("%1 — %2: %3")
                               .arg(accountLabel.toHtmlEscaped(),
                                    mimeLabel.toHtmlEscaped(),
                                    value.toHtmlEscaped()));
        }
    }

    if (m_accountCreationPending)
    {
        pending.append(tr("Create local account %1%2")
                           .arg(m_pendingUsername.toHtmlEscaped(),
                                m_pendingAdministrator ? tr(" (administrator)") : QString()));
    }

    if (pending.isEmpty())
    {
        return {};
    }

    return m_statusMessage + QStringLiteral("<br/><b>")
        + tr("Pending changes:").toHtmlEscaped()
        + QStringLiteral("</b><br/>")
        + pending.join(QStringLiteral("<br/>"));
}

bool
N0ctOSUsersViewStep::isNextEnabled() const
{
    if (m_installMode && m_pageId == QStringLiteral("accounts"))
    {
        return m_ready && m_accountCreationPending;
    }
    return m_ready;
}

bool
N0ctOSUsersViewStep::shouldValidateBeforeExecution() const
{
    // Only primary account creation is a mandatory fresh-install step.
    // Apps and existing-account preferences are optional sidebar pages.
    return m_installMode && m_pageId == QStringLiteral("accounts");
}

bool
N0ctOSUsersViewStep::isBackEnabled() const
{
    return true;
}

bool
N0ctOSUsersViewStep::isAtBeginning() const
{
    return true;
}

bool
N0ctOSUsersViewStep::isAtEnd() const
{
    return true;
}

void
N0ctOSUsersViewStep::onActivate()
{
    if (m_installMode && m_pageId == QStringLiteral("apps"))
    {
        auto* queue = Calamares::JobQueue::instance();
        auto* storage = queue ? queue->globalStorage() : nullptr;
        const QString username = storage
            ? storage->value(QStringLiteral("username")).toString().trimmed()
            : QString();
        if (username.isEmpty())
        {
            setStatus(
                tr("Complete the account details first. Application defaults will be saved for that account."),
                false);
        }
        else
        {
            if (m_installUsername != username)
            {
                m_installUsername = username;
                m_currentDefaults.clear();
                m_changesByUid.remove(-1);
            }

            scanAvailableApplications();
            rebuildPreferenceRows();
            setStatus(tr("Choose defaults for %1, then click Apply to stage them for the new account.")
                          .arg(m_installUsername.toHtmlEscaped()), true);
        }
    }

    // Preserve QmlViewStep's activation lifecycle so QML hooks and
    // activatedInCalamares state continue to behave as expected.
    Calamares::QmlViewStep::onActivate();
}

int
N0ctOSUsersViewStep::selectedAccountIndex() const
{
    for (int i = 0; i < m_accounts.size(); ++i)
    {
        if (m_accounts.at(i).toMap().value(QStringLiteral("uid")).toInt() == m_selectedUid)
        {
            return i;
        }
    }
    return -1;
}

bool
N0ctOSUsersViewStep::runJsonCommand(
    const QStringList& arguments,
    QJsonObject* result,
    QString* error) const
{
    if (m_setupExecutable.isEmpty())
    {
        if (error)
        {
            *error = tr("n0ct-setup is not installed or is not available in PATH.");
        }
        return false;
    }

    QProcess process;
    process.setProgram(m_setupExecutable);
    process.setArguments(arguments);
    process.start();

    if (!process.waitForStarted(3000))
    {
        if (error)
        {
            *error = process.errorString();
        }
        return false;
    }

    if (!process.waitForFinished(10000))
    {
        process.kill();
        process.waitForFinished();
        if (error)
        {
            *error = tr("n0ct-setup did not respond before the timeout.");
        }
        return false;
    }

    if (process.exitStatus() != QProcess::NormalExit || process.exitCode() != 0)
    {
        if (error)
        {
            *error = QString::fromLocal8Bit(process.readAllStandardError()).trimmed();
            if (error->isEmpty())
            {
                *error = tr("n0ct-setup exited with status %1.").arg(process.exitCode());
            }
        }
        return false;
    }

    QJsonParseError parseError;
    const QJsonDocument document = QJsonDocument::fromJson(process.readAllStandardOutput(), &parseError);
    if (parseError.error != QJsonParseError::NoError || !document.isObject())
    {
        if (error)
        {
            *error = tr("n0ct-setup returned invalid JSON: %1").arg(parseError.errorString());
        }
        return false;
    }

    if (result)
    {
        *result = document.object();
    }
    return true;
}

void
N0ctOSUsersViewStep::setConfigurationMap(const QVariantMap& configurationMap)
{
    m_pageId = moduleInstanceKey().id();
    if (m_pageId == QStringLiteral("n0ctosusers") || m_pageId.isEmpty())
    {
        m_pageId = QStringLiteral("apps");
    }
    emit pageChanged();

    const QString configuredExecutable = Calamares::getString(
        configurationMap, QStringLiteral("setupExecutable"));
    if (!configuredExecutable.isEmpty())
    {
        m_setupExecutable = configuredExecutable;
    }
    const QString managerCommand = Calamares::getString(
        configurationMap, QStringLiteral("appManagerCommand"));
    if (!managerCommand.trimmed().isEmpty())
    {
        m_appManagerCommand = managerCommand.trimmed();
    }

    if (m_installMode)
    {
        m_canManageOthers = true;
        emit accountsChanged();
        loadAvailableShells();
        if (m_pageId == QStringLiteral("apps"))
        {
            setStatus(tr("Waiting for the account details from the Accounts page…"), false);
        }
        else
        {
            setStatus(tr("Create the primary account, then continue to Apps to choose its defaults."), true);
        }
    }
    else
    {
        loadAvailableShells();
        reloadAccounts();
    }
    Calamares::QmlViewStep::setConfigurationMap(configurationMap);
}

void
N0ctOSUsersViewStep::loadAvailableShells()
{
    QJsonObject response;
    QString error;
    if (!runJsonCommand({QStringLiteral("shells"), QStringLiteral("--json")}, &response, &error))
    {
        m_availableShells.clear();
        emit availableShellsChanged();
        qWarning() << "Could not load available login shells:" << error;
        return;
    }

    m_availableShells.clear();
    for (const QJsonValue& value : response.value(QStringLiteral("shells")).toArray())
    {
        if (!value.isObject())
        {
            continue;
        }
        const QJsonObject shell = value.toObject();
        const QString path = shell.value(QStringLiteral("path")).toString();
        const QString name = shell.value(QStringLiteral("name")).toString();
        if (!path.isEmpty() && !name.isEmpty())
        {
            m_availableShells.append(QVariantMap{
                {QStringLiteral("path"), path},
                {QStringLiteral("name"), name}
            });
        }
    }

    std::stable_sort(m_availableShells.begin(), m_availableShells.end(),
        [](const QVariant& left, const QVariant& right)
        {
            return QString::localeAwareCompare(
                left.toMap().value(QStringLiteral("name")).toString().toCaseFolded(),
                right.toMap().value(QStringLiteral("name")).toString().toCaseFolded()) < 0;
        });
    emit availableShellsChanged();
}

QVariantMap
N0ctOSUsersViewStep::selectedAccount() const
{
    for (const QVariant& row : m_accounts)
    {
        const QVariantMap account = row.toMap();
        if (account.value(QStringLiteral("uid")).toInt() == m_selectedUid)
        {
            return account;
        }
    }
    return {};
}

void
N0ctOSUsersViewStep::reloadAccounts()
{
    setStatus(tr("Loading local accounts…"), false);

    QJsonObject response;
    QString error;
    if (!runJsonCommand({QStringLiteral("accounts"), QStringLiteral("--json")}, &response, &error))
    {
        m_accounts.clear();
        m_selectedUid = -1;
        m_canManageOthers = false;
        emit accountsChanged();
        emit selectedAccountChanged();
        setStatus(tr("Could not load accounts: %1").arg(error), false);
        return;
    }

    m_canManageOthers = response.value(QStringLiteral("can_manage_others")).toBool();
    const int previouslySelectedUid = m_selectedUid;
    m_accounts.clear();

    const QJsonArray accounts = response.value(QStringLiteral("accounts")).toArray();
    for (const QJsonValue& value : accounts)
    {
        if (!value.isObject())
        {
            continue;
        }

        const QJsonObject account = value.toObject();
        const int uid = account.value(QStringLiteral("uid")).toInt(-1);
        const QString username = account.value(QStringLiteral("username")).toString();
        const QString fullName = account.value(QStringLiteral("full_name")).toString();
        if (uid <= 0 || username.isEmpty())
        {
            continue;
        }

        const QString label = fullName.isEmpty() || fullName == username
            ? username
            : QStringLiteral("%1 (%2)").arg(fullName, username);

        m_accounts.append(QVariantMap{
            {QStringLiteral("uid"), uid},
            {QStringLiteral("username"), username},
            {QStringLiteral("fullName"), fullName},
            {QStringLiteral("label"), label},
            {QStringLiteral("shell"), account.value(QStringLiteral("shell")).toString()},
            {QStringLiteral("isAdministrator"), account.value(QStringLiteral("is_administrator")).toBool()},
            {QStringLiteral("isCurrent"), account.value(QStringLiteral("is_current")).toBool()}
        });
    }

    std::stable_sort(m_accounts.begin(), m_accounts.end(),
        [](const QVariant& left, const QVariant& right)
        {
            return QString::localeAwareCompare(
                left.toMap().value(QStringLiteral("label")).toString().toCaseFolded(),
                right.toMap().value(QStringLiteral("label")).toString().toCaseFolded()) < 0;
        });

    emit accountsChanged();

    if (m_accounts.isEmpty())
    {
        m_selectedUid = -1;
        emit selectedAccountChanged();
        setStatus(tr("No eligible local user accounts were found."), false);
        return;
    }

    int initialUid = -1;
    for (const QVariant& row : m_accounts)
    {
        if (row.toMap().value(QStringLiteral("uid")).toInt() == previouslySelectedUid)
        {
            initialUid = previouslySelectedUid;
            break;
        }
    }
    for (const QVariant& row : m_accounts)
    {
        const QVariantMap account = row.toMap();
        if (initialUid >= 0)
        {
            break;
        }
        if (account.value(QStringLiteral("isCurrent")).toBool())
        {
            initialUid = account.value(QStringLiteral("uid")).toInt();
            break;
        }
    }
    if (initialUid < 0)
    {
        initialUid = m_accounts.first().toMap().value(QStringLiteral("uid")).toInt();
    }

    selectAccount(initialUid);
    emit selectedAccountChanged();
}

void
N0ctOSUsersViewStep::selectAccount(int uid)
{
    bool permitted = false;
    for (const QVariant& row : m_accounts)
    {
        if (row.toMap().value(QStringLiteral("uid")).toInt() == uid)
        {
            permitted = true;
            break;
        }
    }

    if (!permitted)
    {
        setStatus(tr("That account is not available to the current administrator."), false);
        return;
    }

    if (m_selectedUid == uid && m_ready)
    {
        return;
    }

    m_selectedUid = uid;
    emit selectedAccountChanged();
    loadSelectedPreferences();
}

bool
N0ctOSUsersViewStep::queueAccountCreation(
    const QString& username,
    const QString& fullName,
    const QString& shell,
    const QString& password,
    bool administrator
)
{
    if (!m_installMode && !m_canManageOthers)
    {
        setStatus(tr("Only an administrator can create local accounts."), false);
        return false;
    }
    if (m_accountCreationPending)
    {
        setStatus(tr("An account creation request is already queued."), false);
        return false;
    }

    static const QRegularExpression usernamePattern(
        QStringLiteral("^[a-z_][a-z0-9_-]{0,30}$"));
    if (!usernamePattern.match(username).hasMatch())
    {
        setStatus(tr("Use a lowercase username with letters, digits, underscores or hyphens."), false);
        return false;
    }

    const QString normalizedFullName = fullName.trimmed();
    if (normalizedFullName.isEmpty() || normalizedFullName.size() > 128
        || normalizedFullName.contains(QLatin1Char(':'))
        || normalizedFullName.contains(QRegularExpression(QStringLiteral("[\\\\x00-\\\\x1f\\\\x7f]"))))
    {
        setStatus(tr("Enter a full name using 1 to 128 printable characters."), false);
        return false;
    }

    if (password.size() < 8 || password.size() > 4096
        || password.contains(QLatin1Char(':'))
        || password.contains(QLatin1Char('\n'))
        || password.contains(QLatin1Char('\r'))
        || password.contains(QChar(0)))
    {
        setStatus(tr("The password must be at least 8 characters and cannot contain a colon or line break."), false);
        return false;
    }

    bool shellAvailable = false;
    for (const QVariant& value : m_availableShells)
    {
        if (value.toMap().value(QStringLiteral("path")).toString() == shell)
        {
            shellAvailable = true;
            break;
        }
    }
    if (!shellAvailable)
    {
        setStatus(tr("Select a valid login shell."), false);
        return false;
    }

    m_pendingUsername = username;
    m_pendingFullName = normalizedFullName;
    if (m_installMode)
    {
        m_installUsername = username;
        emit statusMessageChanged();
        if (auto* queue = Calamares::JobQueue::instance())
        {
            if (auto* storage = queue->globalStorage())
            {
                storage->insert(QStringLiteral("username"), username);
                storage->insert(QStringLiteral("fullname"), normalizedFullName);
                storage->insert(QStringLiteral("userShell"), shell);
                storage->insert(QStringLiteral("hostname"), QStringLiteral("n0ctos-%1").arg(username));
                if (administrator)
                {
                    storage->insert(QStringLiteral("sudoersGroup"), QStringLiteral("wheel"));
                }
            }
        }
    }
    m_pendingShell = shell;
    m_pendingPassword = password;
    m_pendingAdministrator = administrator;
    m_accountCreationPending = true;
    m_accountCreationJobCreated = false;
    emit accountCreationChanged();
    setStatus(tr("The new account will be created when you continue."), true);
    return true;
}

void
N0ctOSUsersViewStep::loadSelectedPreferences()
{
    if (m_selectedUid < 0)
    {
        setStatus(tr("Select an account to edit its application defaults."), false);
        return;
    }

    setStatus(tr("Loading application defaults…"), false);

    QJsonObject response;
    QString error;
    if (!runJsonCommand({
            QStringLiteral("status"),
            QStringLiteral("--json"),
            QStringLiteral("--target-uid"),
            QString::number(m_selectedUid)
        }, &response, &error))
    {
        setStatus(tr("Could not load preferences for the selected account: %1").arg(error), false);
        return;
    }

    m_currentDefaults.clear();
    const QJsonObject preferences = response.value(QStringLiteral("preferences")).toObject();
    const QJsonObject defaults = preferences.value(QStringLiteral("xdg_defaults")).toObject();
    for (auto it = defaults.begin(); it != defaults.end(); ++it)
    {
        if (it.value().isString())
        {
            m_currentDefaults.insert(it.key(), it.value().toString());
        }
    }

    scanAvailableApplications();
    rebuildPreferenceRows();
    setStatus(m_canManageOthers
                  ? tr("Edit the selected account's defaults, then click Apply to save.")
                  : tr("Edit your defaults, then click Apply to save."),
              true);
}

void
N0ctOSUsersViewStep::scanAvailableApplications()
{
    QMap<QString, QString> entries;
    m_applicationPaths.clear();

    auto readDirectory = [this, &entries](const QString& directory)
    {
        QDir dir(directory);
        const QFileInfoList files = dir.entryInfoList(
            {QStringLiteral("*.desktop")}, QDir::Files | QDir::Readable, QDir::Name);

        for (const QFileInfo& file : files)
        {
            const QString desktopId = file.fileName();
            if (entries.contains(desktopId))
            {
                continue;
            }

            QSettings settings(file.absoluteFilePath(), QSettings::IniFormat);
            settings.beginGroup(QStringLiteral("Desktop Entry"));
            const QString type = settings.value(QStringLiteral("Type"), QStringLiteral("Application")).toString();
            const bool hidden = settings.value(QStringLiteral("Hidden"), false).toBool();
            const bool noDisplay = settings.value(QStringLiteral("NoDisplay"), false).toBool();
            const QString name = settings.value(QStringLiteral("Name")).toString().trimmed();
            settings.endGroup();

            if (type == QStringLiteral("Application") && !hidden && !noDisplay && !name.isEmpty())
            {
                entries.insert(desktopId, name);
                m_applicationPaths.insert(desktopId, file.absoluteFilePath());
            }
        }
    };

    if (m_installMode)
    {
        const auto* system = Calamares::System::instance();
        if (system)
        {
            readDirectory(system->targetPath(QStringLiteral("/usr/local/share/applications")));
            readDirectory(system->targetPath(QStringLiteral("/usr/share/applications")));
        }
    }
    else
    {
        struct passwd* account = getpwuid(static_cast<uid_t>(m_selectedUid));
        if (account && account->pw_dir)
        {
            readDirectory(QDir(QString::fromLocal8Bit(account->pw_dir))
                              .filePath(QStringLiteral(".local/share/applications")));
        }
        readDirectory(QStringLiteral("/usr/local/share/applications"));
        readDirectory(QStringLiteral("/usr/share/applications"));
    }

    for (auto it = m_currentDefaults.cbegin(); it != m_currentDefaults.cend(); ++it)
    {
        const QString desktopId = it.value().toString();
        if (!desktopId.isEmpty() && !entries.contains(desktopId))
        {
            entries.insert(desktopId, desktopId);
        }
    }

    m_availableApplications.clear();
    m_availableApplications.append(QVariantMap{
        {QStringLiteral("desktopId"), QString()},
        {QStringLiteral("name"), tr("Use system default")}
    });
    for (auto it = entries.cbegin(); it != entries.cend(); ++it)
    {
        m_availableApplications.append(QVariantMap{
            {QStringLiteral("desktopId"), it.key()},
            {QStringLiteral("name"), it.value()}
        });
    }

    std::stable_sort(m_availableApplications.begin(), m_availableApplications.end(),
        [](const QVariant& left, const QVariant& right)
        {
            return QString::localeAwareCompare(
                left.toMap().value(QStringLiteral("name")).toString().toCaseFolded(),
                right.toMap().value(QStringLiteral("name")).toString().toCaseFolded()) < 0;
        });
    emit availableApplicationsChanged();
}

void
N0ctOSUsersViewStep::rebuildPreferenceRows()
{
    m_preferenceRows.clear();
    const int selectionKey = m_installMode ? -1 : m_selectedUid;

    for (const MimeChoice& choice : MIME_CHOICES)
    {
        const QString mimeType = QString::fromLatin1(choice.type);
        QVariantMap row{
            {QStringLiteral("mimeType"), mimeType},
            {QStringLiteral("label"), tr(choice.label)},
            {QStringLiteral("desktopId"), m_currentDefaults.value(mimeType)}
        };

        const auto pending = m_changesByUid.constFind(selectionKey);
        if (pending != m_changesByUid.cend() && pending->contains(mimeType))
        {
            row.insert(QStringLiteral("desktopId"), pending->value(mimeType).toString());
        }
        m_preferenceRows.append(row);
    }

    emit preferenceRowsChanged();
}

void
N0ctOSUsersViewStep::setDefaultApplication(const QString& mimeType, const QString& desktopId)
{
    bool knownMime = false;
    for (const MimeChoice& choice : MIME_CHOICES)
    {
        if (mimeType == QString::fromLatin1(choice.type))
        {
            knownMime = true;
            break;
        }
    }

    if (!knownMime || (m_installMode ? m_installUsername.isEmpty() : m_selectedUid < 0))
    {
        return;
    }

    if (!desktopId.isEmpty())
    {
        if (!DESKTOP_ID_RX.match(desktopId).hasMatch())
        {
            return;
        }

        const bool installed = std::any_of(
            m_availableApplications.cbegin(),
            m_availableApplications.cend(),
            [&desktopId](const QVariant& application)
            {
                return application.toMap().value(QStringLiteral("desktopId")).toString() == desktopId;
            });
        if (!installed)
        {
            return;
        }
    }

    const int selectionKey = m_installMode ? -1 : m_selectedUid;
    m_changesByUid[selectionKey].insert(
        mimeType, desktopId.isEmpty() ? QVariant() : QVariant(desktopId));
    if (m_installMode)
    {
        m_preferencesApplyRequested = false;
    }
    rebuildPreferenceRows();
}

bool
N0ctOSUsersViewStep::openAppManager()
{
    const QString managerMime = QStringLiteral("x-scheme-handler/n0ctos-package-manager");
    const int selectionKey = m_installMode ? -1 : m_selectedUid;
    const QVariantMap pending = m_changesByUid.value(selectionKey);
    const QString desktopId = pending.contains(managerMime)
        ? pending.value(managerMime).toString()
        : m_currentDefaults.value(managerMime).toString();

    const QString desktopPath = m_applicationPaths.value(desktopId);
    if (!desktopPath.isEmpty())
    {
        QSettings desktop(desktopPath, QSettings::IniFormat);
        desktop.beginGroup(QStringLiteral("Desktop Entry"));
        QString execLine = desktop.value(QStringLiteral("Exec")).toString().trimmed();
        desktop.endGroup();

        QStringList command = QProcess::splitCommand(execLine);
        for (int i = command.size() - 1; i >= 0; --i)
        {
            command[i].remove(QRegularExpression(QStringLiteral("%[fFuUick]")));
            if (command[i].isEmpty())
            {
                command.removeAt(i);
            }
        }

        if (!command.isEmpty())
        {
            const QString executable = QStandardPaths::findExecutable(command.takeFirst());
            QString launchError;
            if (!executable.isEmpty() && startInDesktopSession(executable, command, &launchError))
            {
                setStatus(tr("Opened %1 in your desktop session.").arg(desktopId), true);
                return true;
            }
        }
    }

    const QString executable = QStandardPaths::findExecutable(m_appManagerCommand);
    if (executable.isEmpty())
    {
        setStatus(tr("The configured app manager (%1) is not installed.")
                      .arg(m_appManagerCommand.toHtmlEscaped()), m_ready);
        return false;
    }

    QString launchError;
    if (!startInDesktopSession(executable, {}, &launchError))
    {
        setStatus(
            tr("Could not open the N0ctOS app manager: %1")
                .arg(launchError.toHtmlEscaped()),
            m_ready);
        return false;
    }

    setStatus(tr("Opened the N0ctOS app manager in your desktop session."), true);
    return true;
}


void
N0ctOSUsersViewStep::applyPendingChanges()
{
    if (m_pageId != QStringLiteral("apps") || !preferencesHaveChanges())
    {
        emit pendingApplyFinished(true, tr("No application-default changes to apply."));
        return;
    }
    if (m_applying)
    {
        emit pendingApplyFinished(false, tr("The Apps page is already applying changes."));
        return;
    }
    if (!m_ready)
    {
        emit pendingApplyFinished(true, tr("No application-default changes have been loaded."));
        return;
    }

    m_bulkApplyInProgress = !m_installMode;
    const bool accepted = applyPreferences();
    if (!accepted)
    {
        m_bulkApplyInProgress = false;
        emit pendingApplyFinished(false, tr("Application defaults could not be applied."));
        return;
    }

    if (m_installMode || !m_applying)
    {
        m_bulkApplyInProgress = false;
        emit pendingApplyFinished(true, m_statusMessage);
    }
}

bool
N0ctOSUsersViewStep::applyPreferences()
{
    if (m_applying)
    {
        return false;
    }

    const int selectionKey = m_installMode ? -1 : m_selectedUid;
    const QVariantMap changes = m_changesByUid.value(selectionKey);
    if (changes.isEmpty())
    {
        setStatus(tr("There are no application-default changes to apply."), true);
        return false;
    }

    if (m_installMode)
    {
        if (m_installUsername.trimmed().isEmpty())
        {
            setStatus(tr("Create the primary account before applying its application defaults."), false);
            return false;
        }
        m_preferencesApplyRequested = true;
        setStatus(tr("Application defaults are staged for %1 and will be applied after the account is created.")
                      .arg(m_installUsername.toHtmlEscaped()), true);
        return true;
    }

    QJsonObject xdgDefaults;
    for (auto it = changes.cbegin(); it != changes.cend(); ++it)
    {
        if (!it.value().isValid() || it.value().isNull() || it.value().toString().isEmpty())
        {
            xdgDefaults.insert(it.key(), QJsonValue::Null);
        }
        else
        {
            xdgDefaults.insert(it.key(), it.value().toString());
        }
    }

    const QJsonObject preferences{
        {QStringLiteral("xdg_defaults"), xdgDefaults},
        {QStringLiteral("keybindings"), QJsonObject{}}
    };
    const QJsonObject templateObject{
        {QStringLiteral("schema_version"), 1},
        {QStringLiteral("system"), QJsonObject{}},
        {QStringLiteral("preferences"), preferences}
    };

    QTemporaryFile temporary;
    if (!temporary.open())
    {
        setErrorMessage(temporary.errorString());
        setStatus(tr("Could not create a temporary preferences file."), true);
        return false;
    }
    const QByteArray payload = QJsonDocument(templateObject).toJson(QJsonDocument::Compact);
    if (temporary.write(payload) != payload.size() || !temporary.flush())
    {
        setErrorMessage(temporary.errorString());
        setStatus(tr("Could not write the temporary preferences file."), true);
        return false;
    }
    const QString templatePath = temporary.fileName();
    temporary.setAutoRemove(false);
    temporary.close();

    m_preferencesTemporaryPath = templatePath;
    m_preferencesOutput.clear();
    m_preferencesError.clear();
    setErrorMessage(QString{});
    m_applying = true;
    emit applyingChanged();
    setStatus(tr("Starting application-default update…"), false);

    auto* process = new QProcess(this);
    m_preferencesProcess = process;
    process->setProgram(m_setupExecutable);
    process->setArguments({
        QStringLiteral("apply"),
        templatePath,
        QStringLiteral("--target-uid"),
        QString::number(m_selectedUid)
    });
    process->setProcessChannelMode(QProcess::SeparateChannels);

    const auto updateProgressText = [this]()
    {
        QString output = QString::fromLocal8Bit(m_preferencesOutput + '\n' + m_preferencesError);
        output.remove(QRegularExpression(QStringLiteral("\\x1B\\[[0-9;]*[A-Za-z]")));
        const QStringList lines = output.split(
            QRegularExpression(QStringLiteral("[\\r\\n]+")), Qt::SkipEmptyParts);
        if (!lines.isEmpty())
        {
            const QString currentLine = lines.constLast().trimmed().left(160);
            if (!currentLine.isEmpty())
            {
                setStatus(tr("Applying · %1").arg(currentLine), false);
            }
        }
    };

    connect(process, &QProcess::readyReadStandardOutput, this, [this, process, updateProgressText]()
    {
        m_preferencesOutput += process->readAllStandardOutput();
        updateProgressText();
    });
    connect(process, &QProcess::readyReadStandardError, this, [this, process, updateProgressText]()
    {
        m_preferencesError += process->readAllStandardError();
        updateProgressText();
    });
    connect(process, QOverload<int, QProcess::ExitStatus>::of(&QProcess::finished),
            this, [this, process, changes, selectionKey, templatePath](int exitCode, QProcess::ExitStatus exitStatus)
    {
        m_preferencesOutput += process->readAllStandardOutput();
        m_preferencesError += process->readAllStandardError();

        if (m_preferencesProcess != process)
        {
            process->deleteLater();
            return;
        }

        m_preferencesProcess = nullptr;
        QFile::remove(templatePath);
        m_preferencesTemporaryPath.clear();
        m_applying = false;
        emit applyingChanged();

        if (exitStatus == QProcess::NormalExit && exitCode == 0)
        {
            for (auto it = changes.cbegin(); it != changes.cend(); ++it)
            {
                if (!it.value().isValid() || it.value().isNull() || it.value().toString().isEmpty())
                {
                    m_currentDefaults.remove(it.key());
                }
                else
                {
                    m_currentDefaults.insert(it.key(), it.value());
                }
            }
            m_changesByUid.remove(selectionKey);
            rebuildPreferenceRows();
            setErrorMessage(QString{});
            setStatus(tr("Application defaults applied successfully."), true);
        }
        else
        {
            QString detail = QString::fromLocal8Bit(m_preferencesError).trimmed();
            if (detail.isEmpty())
            {
                detail = QString::fromLocal8Bit(m_preferencesOutput).trimmed();
            }
            if (detail.isEmpty())
            {
                detail = tr("n0ct-setup exited with status %1.").arg(exitCode);
            }
            detail.remove(QRegularExpression(QStringLiteral("\\x1B\\[[0-9;]*[A-Za-z]")));
            detail = detail.trimmed().left(2400);
            setErrorMessage(detail);
            setStatus(tr("Could not apply application defaults. Review the error above."), true);
        }

        if (m_bulkApplyInProgress)
        {
            const bool succeeded = exitStatus == QProcess::NormalExit && exitCode == 0;
            m_bulkApplyInProgress = false;
            emit pendingApplyFinished(
                succeeded,
                succeeded
                    ? tr("Application defaults applied successfully.")
                    : tr("Application defaults could not be applied. Review the error shown on the page."));
        }

        process->deleteLater();
    });
    connect(process, &QProcess::errorOccurred, this, [this, process, templatePath](QProcess::ProcessError error)
    {
        if (error != QProcess::FailedToStart || m_preferencesProcess != process)
        {
            return;
        }

        const QString detail = process->errorString();
        m_preferencesProcess = nullptr;
        QFile::remove(templatePath);
        m_preferencesTemporaryPath.clear();
        m_applying = false;
        emit applyingChanged();
        setErrorMessage(detail);
        setStatus(tr("Could not start n0ct-setup. Review the error above."), true);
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
N0ctOSUsersViewStep::applyAccountChanges(
    const QString& fullName,
    const QString& shell,
    const QString& password,
    bool administrator)
{
    if (m_installMode || m_selectedUid < 0)
    {
        setStatus(tr("Select an existing account in Modify mode before editing it."), false);
        return false;
    }

    QStringList arguments{
        QStringLiteral("user-update"),
        QStringLiteral("--uid"), QString::number(m_selectedUid),
        QStringLiteral("--full-name"), fullName.trimmed(),
        QStringLiteral("--shell"), shell,
        QStringLiteral("--json")
    };
    if (m_canManageOthers)
    {
        arguments.append(administrator
            ? QStringLiteral("--administrator")
            : QStringLiteral("--no-administrator"));
    }
    if (!password.isEmpty())
    {
        arguments.append(QStringLiteral("--password-stdin"));
    }

    QProcess process;
    process.setProgram(m_setupExecutable);
    process.setArguments(arguments);
    process.start();
    if (!process.waitForStarted(3000))
    {
        setStatus(tr("Could not start n0ct-setup: %1").arg(process.errorString()), false);
        return false;
    }
    if (!password.isEmpty())
    {
        QByteArray secret = password.toUtf8();
        secret.append('\n');
        const qint64 expected = secret.size();
        const qint64 written = process.write(secret);
        secret.fill('\0');
        process.closeWriteChannel();
        if (written != expected)
        {
            process.kill();
            process.waitForFinished();
            setStatus(tr("Could not send the account password securely to n0ct-setup."), false);
            return false;
        }
    }
    else
    {
        process.closeWriteChannel();
    }

    if (!process.waitForFinished(30000))
    {
        process.kill();
        process.waitForFinished();
        setStatus(tr("Account update timed out."), false);
        return false;
    }
    if (process.exitStatus() != QProcess::NormalExit || process.exitCode() != 0)
    {
        QString detail = QString::fromLocal8Bit(process.readAllStandardError()).trimmed();
        if (detail.isEmpty())
        {
            detail = tr("n0ct-setup exited with status %1.").arg(process.exitCode());
        }
        setStatus(tr("Could not update the selected account: %1").arg(detail), false);
        return false;
    }

    reloadAccounts();
    setStatus(tr("Account details updated successfully."), true);
    return true;
}

bool
N0ctOSUsersViewStep::deleteSelectedAccount()
{
    if (m_installMode || !m_canManageOthers || m_selectedUid < 0)
    {
        setStatus(tr("Only an administrator can remove an existing account."), false);
        return false;
    }
    if (selectedAccount().value(QStringLiteral("isCurrent")).toBool())
    {
        setStatus(tr("The currently logged-in account cannot be removed."), false);
        return false;
    }

    QProcess process;
    process.setProgram(m_setupExecutable);
    process.setArguments({
        QStringLiteral("user-delete"),
        QStringLiteral("--uid"), QString::number(m_selectedUid),
        QStringLiteral("--json")
    });
    process.start();
    if (!process.waitForStarted(3000))
    {
        setStatus(tr("Could not start n0ct-setup: %1").arg(process.errorString()), false);
        return false;
    }
    if (!process.waitForFinished(60000))
    {
        process.kill();
        process.waitForFinished();
        setStatus(tr("Account removal timed out."), false);
        return false;
    }
    if (process.exitStatus() != QProcess::NormalExit || process.exitCode() != 0)
    {
        QString detail = QString::fromLocal8Bit(process.readAllStandardError()).trimmed();
        if (detail.isEmpty())
        {
            detail = tr("n0ct-setup exited with status %1.").arg(process.exitCode());
        }
        setStatus(tr("Could not remove the selected account: %1").arg(detail), false);
        return false;
    }

    m_selectedUid = -1;
    emit selectedAccountChanged();
    reloadAccounts();
    setStatus(tr("Account removed successfully."), true);
    return true;
}

void
N0ctOSUsersViewStep::clearDefaultApplication(const QString& mimeType)
{
    setDefaultApplication(mimeType, QString());
}

Calamares::JobList
N0ctOSUsersViewStep::jobs() const
{
    Calamares::JobList result;
    if (m_accountCreationPending && !m_accountCreationJobCreated)
    {
        result.append(Calamares::job_ptr(new N0ctOSCreateUserJob(
            m_setupExecutable,
            m_pendingUsername,
            m_pendingFullName,
            m_pendingShell,
            m_pendingPassword,
            m_pendingAdministrator,
            m_installMode
        )));
        m_pendingPassword.fill(QChar(0));
        m_accountCreationJobCreated = true;
    }

    if (m_installMode && m_preferencesApplyRequested)
    {
        for (auto it = m_changesByUid.cbegin(); it != m_changesByUid.cend(); ++it)
        {
            if (!it.value().isEmpty())
            {
                const bool applyToInstallTarget = it.key() == -1;
                result.append(Calamares::job_ptr(
                    new N0ctOSPreferencesJob(
                        m_setupExecutable,
                        it.key(),
                        it.value(),
                        applyToInstallTarget,
                        applyToInstallTarget ? m_installUsername : QString())));
            }
        }
    }
    return result;
}

bool
N0ctOSUsersViewStep::preferencesHaveChanges() const
{
    const int selectionKey = m_installMode ? -1 : m_selectedUid;
    return !m_changesByUid.value(selectionKey).isEmpty();
}


void
N0ctOSUsersViewStep::setErrorMessage(const QString& message)
{
    if (m_errorMessage != message)
    {
        m_errorMessage = message;
        emit errorMessageChanged();
    }
}


void
N0ctOSUsersViewStep::setStatus(const QString& message, bool ready)
{
    if (m_statusMessage != message)
    {
        m_statusMessage = message;
        emit statusMessageChanged();
    }
    if (m_ready != ready)
    {
        m_ready = ready;
        emit readyChanged();
        emit nextStatusChanged(ready);
    }
}
