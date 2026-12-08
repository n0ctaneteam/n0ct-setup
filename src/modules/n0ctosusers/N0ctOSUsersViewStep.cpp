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
#include "ViewManager.h"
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
    const char* id;
    const char* label;
    const char* types;
};

const MimeChoice MIME_CHOICES[] = {
    { "browser", "Browser", "x-scheme-handler/http;x-scheme-handler/https;text/html" },
    { "email", "Email", "x-scheme-handler/mailto" },
    { "file-manager", "File Explorer", "inode/directory" },
    { "text-editor", "Text Editor", "text/plain;text/markdown;application/json;application/xml" },
    { "pdf-viewer", "PDF Viewer", "application/pdf" },
    { "image-viewer", "Image Viewer", "image/png;image/jpeg;image/webp;image/gif;image/svg+xml;image/avif" },
    { "video-player", "Video Player", "video/mp4;video/webm;video/x-matroska" },
    { "audio-player", "Audio Player", "audio/mpeg;audio/ogg;audio/flac;audio/wav" },
    { "archive-manager", "Archive Manager", "application/zip;application/x-tar;application/gzip;application/x-xz;application/x-7z-compressed;application/vnd.rar" }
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
        QStringList applicationsToAdd = {},
        QStringList applicationsToRemove = {},
        bool installTarget = false,
        QString installUsername = QString())
        : m_executable(std::move(executable))
        , m_targetUid(targetUid)
        , m_changes(std::move(changes))
        , m_applicationsToAdd(std::move(applicationsToAdd))
        , m_applicationsToRemove(std::move(applicationsToRemove))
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
        if (m_changes.isEmpty() && m_applicationsToAdd.isEmpty() && m_applicationsToRemove.isEmpty())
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
        QJsonArray applicationsToAdd;
        for (const QString& application : m_applicationsToAdd)
        {
            applicationsToAdd.append(application);
        }
        QJsonArray applicationsToRemove;
        for (const QString& application : m_applicationsToRemove)
        {
            applicationsToRemove.append(application);
        }
        const QJsonObject systemAdd = applicationsToAdd.isEmpty()
            ? QJsonObject{}
            : QJsonObject{{QStringLiteral("applications"), applicationsToAdd}};
        const QJsonObject systemRemove = applicationsToRemove.isEmpty()
            ? QJsonObject{}
            : QJsonObject{{QStringLiteral("applications"), applicationsToRemove}};
        const QJsonObject system{
            {QStringLiteral("add"), systemAdd},
            {QStringLiteral("remove"), systemRemove}
        };
        const QJsonObject templateObject{
            {QStringLiteral("schema_version"), 1},
            {QStringLiteral("system"), system},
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
                QString::number(targetUid),
                QStringLiteral("--target-system")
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
    QStringList m_applicationsToAdd;
    QStringList m_applicationsToRemove;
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
    return tr("Choose your browser and the applications used for common file types.");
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

        QStringList describedGroups;
        for (auto change = accountChanges->cbegin(); change != accountChanges->cend(); ++change)
        {
            QString mimeLabel = change.key();
            for (const MimeChoice& choice : MIME_CHOICES)
            {
                const QStringList types = QString::fromLatin1(choice.types)
                    .split(QLatin1Char(';'), Qt::SkipEmptyParts);
                if (types.contains(change.key()))
                {
                    mimeLabel = tr(choice.label);
                    break;
                }
            }
            if (describedGroups.contains(mimeLabel))
            {
                continue;
            }
            describedGroups.append(mimeLabel);

            QString value = !change.value().isValid()
                    || change.value().isNull()
                    || change.value().toString().isEmpty()
                ? tr("Use the system default")
                : change.value().toString();
            if (value.endsWith(QStringLiteral(".desktop")))
            {
                for (const QVariant& application : m_availableApplications)
                {
                    const QVariantMap entry = application.toMap();
                    if (entry.value(QStringLiteral("desktopId")).toString() == value)
                    {
                        value = entry.value(QStringLiteral("name")).toString();
                        break;
                    }
                }
            }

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

    if (m_selectedApplications != m_installedApplications)
    {
        for (const QString& id : m_selectedApplications)
        {
            if (!m_installedApplications.contains(id))
            {
                const QString label = id == QStringLiteral("chromium")
                    ? tr("Chromium")
                    : (id == QStringLiteral("firefox") ? tr("Firefox") : id);
                pending.append(tr("Install browser: %1").arg(label.toHtmlEscaped()));
            }
        }
        for (const QString& id : m_installedApplications)
        {
            if (!m_selectedApplications.contains(id))
            {
                const QString label = id == QStringLiteral("chromium")
                    ? tr("Chromium")
                    : (id == QStringLiteral("firefox") ? tr("Firefox") : id);
                pending.append(tr("Remove browser: %1").arg(label.toHtmlEscaped()));
            }
        }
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
    // Account creation and the Apps page are mandatory in fresh install mode:
    // the Apps page queues the required Chromium package installation.
    return m_installMode
        && (m_pageId == QStringLiteral("accounts") || m_pageId == QStringLiteral("apps"));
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
                m_installTargetSynchronized = false;
            }

            const auto* manager = Calamares::ViewManager::instance();
            const bool postExecution = manager && manager->postExecutionNavigation();
            if (postExecution)
            {
                if (!m_installTargetSynchronized)
                {
                    if (refreshInstallTargetState())
                    {
                        setStatus(tr("Edit browser choices and default applications for %1.")
                                      .arg(m_installUsername.toHtmlEscaped()), true);
                    }
                }
            }
            else
            {
                if (!m_selectedApplications.contains(QStringLiteral("chromium")))
                {
                    m_selectedApplications.append(QStringLiteral("chromium"));
                }
                const int installSelectionKey = -1;
                const QStringList browserMimeTypes{
                    QStringLiteral("x-scheme-handler/http"),
                    QStringLiteral("x-scheme-handler/https"),
                    QStringLiteral("text/html")
                };
                for (const QString& mimeType : browserMimeTypes)
                {
                    if (!m_changesByUid.value(installSelectionKey).contains(mimeType))
                    {
                        m_changesByUid[installSelectionKey].insert(
                            mimeType, QStringLiteral("chromium.desktop"));
                    }
                }
                m_preferencesApplyRequested = true;
                m_installedApplications.clear();
                scanAvailableApplications();
                rebuildPreferenceRows();
                setStatus(tr("Chromium is required and will be installed. Firefox is optional. Choose defaults for %1.")
                              .arg(m_installUsername.toHtmlEscaped()), true);
                emit browserOptionsChanged();
            }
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

bool
N0ctOSUsersViewStep::refreshInstallTargetState()
{
    Calamares::System* system = Calamares::System::instance();
    if (!system || m_installUsername.trimmed().isEmpty())
    {
        return false;
    }

    const auto packagesResult = system->targetEnvCommand(
        {QStringLiteral("pacman"), QStringLiteral("-Qq")},
        QString(), QString(), std::chrono::seconds(20));
    if (packagesResult.getExitCode() != 0)
    {
        m_inventoryNotice = tr(
            "The installed browser state could not be rechecked in the completed installation.");
        setStatus(m_inventoryNotice, true);
        return false;
    }

    const QStringList packages = packagesResult.getOutput().split(
        QLatin1Char('\n'), Qt::SkipEmptyParts);
    m_installedApplications.clear();
    m_changesByUid.remove(-1);
    m_preferencesApplyRequested = false;
    if (packages.contains(QStringLiteral("chromium")))
    {
        m_installedApplications.append(QStringLiteral("chromium"));
    }
    if (packages.contains(QStringLiteral("firefox")))
    {
        m_installedApplications.append(QStringLiteral("firefox"));
    }
    m_selectedApplications = m_installedApplications;

    const auto userResult = system->targetEnvCommand(
        {QStringLiteral("getent"), QStringLiteral("passwd"), m_installUsername},
        QString(), QString(), std::chrono::seconds(10));
    QString home = QStringLiteral("/home/") + m_installUsername;
    if (userResult.getExitCode() == 0)
    {
        const QStringList fields = userResult.getOutput().trimmed().split(QLatin1Char(':'));
        if (fields.size() > 5 && fields.at(5).startsWith(QLatin1Char('/')))
        {
            home = fields.at(5);
        }
    }

    m_currentDefaults.clear();
    const QStringList mimeAppsFiles{
        system->targetPath(home + QStringLiteral("/.config/mimeapps.list")),
        system->targetPath(home + QStringLiteral("/.local/share/applications/mimeapps.list"))
    };
    for (const QString& path : mimeAppsFiles)
    {
        if (!QFileInfo::exists(path))
        {
            continue;
        }
        QSettings mimeApps(path, QSettings::IniFormat);
        mimeApps.beginGroup(QStringLiteral("Default Applications"));
        for (const MimeChoice& choice : MIME_CHOICES)
        {
            const QStringList types = QString::fromLatin1(choice.types)
                .split(QLatin1Char(';'), Qt::SkipEmptyParts);
            for (const QString& mimeType : types)
            {
                if (m_currentDefaults.contains(mimeType) || !mimeApps.contains(mimeType))
                {
                    continue;
                }
                const QString configured = mimeApps.value(mimeType).toString();
                const QString actual = configured.split(QLatin1Char(';'), Qt::SkipEmptyParts)
                    .value(0).trimmed();
                if (!actual.isEmpty())
                {
                    m_currentDefaults.insert(mimeType, actual);
                }
            }
        }
        mimeApps.endGroup();
    }

    scanAvailableApplications();
    rebuildPreferenceRows();
    m_installTargetSynchronized = true;
    emit browserOptionsChanged();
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
    m_inventoryNotice.clear();
    m_installedApplications.clear();

    if (!m_installMode)
    {
        QJsonObject inventory;
        QString inventoryError;
        bool inventoryLoaded = false;
        if (m_canManageOthers
            && runJsonCommand({QStringLiteral("reconcile"), QStringLiteral("applications"), QStringLiteral("--json")},
                              &inventory, &inventoryError)
            && inventory.value(QStringLiteral("available")).toBool())
        {
            inventoryLoaded = true;
            if (inventory.value(QStringLiteral("updated")).toBool())
            {
                m_inventoryNotice = tr(
                    "External browser package changes were detected; saved state was synchronized.");
            }
            for (const QJsonValue& item : inventory.value(QStringLiteral("components")).toArray())
            {
                if (item.isString())
                {
                    m_installedApplications.append(item.toString());
                }
            }
        }

        if (!inventoryLoaded)
        {
            inventory = QJsonObject{};
            if (runJsonCommand({QStringLiteral("detect"), QStringLiteral("applications"), QStringLiteral("--json")},
                               &inventory, &inventoryError)
                && inventory.value(QStringLiteral("available")).toBool())
            {
                for (const QJsonValue& item : inventory.value(QStringLiteral("components")).toArray())
                {
                    if (item.isString())
                    {
                        m_installedApplications.append(item.toString());
                    }
                }
            }
            else if (!inventoryError.isEmpty())
            {
                qWarning() << "Could not verify installed browser packages:" << inventoryError;
            }
        }
        m_selectedApplications = m_installedApplications;
    }

    QJsonObject xdgInventory;
    QString xdgInventoryError;
    if (runJsonCommand(
            {QStringLiteral("reconcile"),
             QStringLiteral("xdg"),
             QStringLiteral("--target-uid"),
             QString::number(m_selectedUid),
             QStringLiteral("--json")},
            &xdgInventory,
            &xdgInventoryError)
        && xdgInventory.value(QStringLiteral("available")).toBool()
        && xdgInventory.value(QStringLiteral("updated")).toBool())
    {
        const QString notice = tr(
            "Saved default handlers were synchronized with the active XDG MIME associations.");
        m_inventoryNotice = m_inventoryNotice.isEmpty()
            ? notice : m_inventoryNotice + QStringLiteral(" ") + notice;
    }
    else if (!xdgInventoryError.isEmpty())
    {
        qWarning() << "Could not reconcile saved XDG defaults:" << xdgInventoryError;
    }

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

    // Compare saved preferences with the live per-user XDG MIME registry.
    // mimeapps.list is what desktop applications actually consult, so manual
    // changes made outside N0ctOS are reflected in the selectors immediately.
    struct passwd* account = getpwuid(static_cast<uid_t>(m_selectedUid));
    if (account && account->pw_dir)
    {
        const QString home = QString::fromLocal8Bit(account->pw_dir);
        // Only per-user MIME overrides belong in preferences.json. When
        // none exists, the selector remains "Use system default" and normal
        // XDG precedence resolves the machine-wide handler.
        const QStringList liveFiles{
            QDir(home).filePath(QStringLiteral(".config/mimeapps.list")),
            QDir(home).filePath(QStringLiteral(".local/share/applications/mimeapps.list"))
        };
        QMap<QString, QString> liveDefaults;
        for (const QString& mimeAppsPath : liveFiles)
        {
            if (!QFileInfo::exists(mimeAppsPath))
            {
                continue;
            }
            QSettings mimeApps(mimeAppsPath, QSettings::IniFormat);
            mimeApps.beginGroup(QStringLiteral("Default Applications"));
            for (const MimeChoice& choice : MIME_CHOICES)
            {
                const QStringList types = QString::fromLatin1(choice.types)
                    .split(QLatin1Char(';'), Qt::SkipEmptyParts);
                for (const QString& mimeType : types)
                {
                    // Earlier files in the list have higher XDG precedence.
                    if (liveDefaults.contains(mimeType) || !mimeApps.contains(mimeType))
                    {
                        continue;
                    }
                    const QString configured = mimeApps.value(mimeType).toString().trimmed();
                    const QString actual = configured.split(QLatin1Char(';'), Qt::SkipEmptyParts)
                        .value(0).trimmed();
                    liveDefaults.insert(mimeType, actual);
                }
            }
            mimeApps.endGroup();
        }

        bool externalDefaults = false;
        for (const MimeChoice& choice : MIME_CHOICES)
        {
            const QStringList types = QString::fromLatin1(choice.types)
                .split(QLatin1Char(';'), Qt::SkipEmptyParts);
            for (const QString& mimeType : types)
            {
                const QString saved = defaults.value(mimeType).toString();
                const QString actual = liveDefaults.value(mimeType);
                if (!saved.isEmpty() && saved != actual)
                {
                    externalDefaults = true;
                }
                if (actual.isEmpty())
                {
                    m_currentDefaults.remove(mimeType);
                }
                else
                {
                    m_currentDefaults.insert(mimeType, actual);
                }
            }
        }
        if (externalDefaults)
        {
            m_inventoryNotice = m_inventoryNotice.isEmpty()
                ? tr("External XDG default changes were detected; displayed defaults match mimeapps.list.")
                : m_inventoryNotice + QStringLiteral(" ")
                    + tr("External XDG default changes were detected.");
        }
    }

    // A read-only account cannot reconcile system ownership, but it can still
    // see whether saved app ownership disagrees with the live package inventory.
    const QJsonObject installed = response.value(QStringLiteral("system")).toObject()
        .value(QStringLiteral("installed")).toObject();
    QStringList savedApplications;
    for (const QJsonValue& value : installed.value(QStringLiteral("applications")).toArray())
    {
        if (value.isString())
        {
            savedApplications.append(value.toString());
        }
    }
    QStringList actualApplications = m_installedApplications;
    savedApplications.sort();
    actualApplications.sort();
    if (savedApplications != actualApplications && m_inventoryNotice.isEmpty())
    {
        m_inventoryNotice = tr(
            "Saved browser state differs from installed packages. The selectors show the detected package state.");
    }

    scanAvailableApplications();

    bool missingDefaultHandler = false;
    for (const MimeChoice& choice : MIME_CHOICES)
    {
        const QStringList types = QString::fromLatin1(choice.types)
            .split(QLatin1Char(';'), Qt::SkipEmptyParts);
        const QString desktopId = m_currentDefaults.value(types.value(0)).toString();
        if (desktopId.isEmpty())
        {
            continue;
        }
        const bool available = std::any_of(
            m_availableApplications.cbegin(), m_availableApplications.cend(),
            [&desktopId](const QVariant& application)
            {
                return application.toMap().value(QStringLiteral("desktopId")).toString() == desktopId;
            });
        if (!available)
        {
            missingDefaultHandler = true;
            for (const QString& mimeType : types)
            {
                m_currentDefaults.remove(mimeType);
            }
        }
    }
    if (missingDefaultHandler)
    {
        const QString notice = tr(
            "One or more saved XDG handlers are no longer installed; those selectors now use the system default.");
        m_inventoryNotice = m_inventoryNotice.isEmpty()
            ? notice : m_inventoryNotice + QStringLiteral(" ") + notice;
    }

    rebuildPreferenceRows();
    QString readyMessage = m_canManageOthers
        ? tr("Edit the selected account's defaults, then click Apply to save.")
        : tr("Edit your defaults, then click Apply to save.");
    if (!m_inventoryNotice.isEmpty())
    {
        readyMessage += QStringLiteral(" ") + m_inventoryNotice;
    }
    setStatus(readyMessage, true);
    emit browserOptionsChanged();
}

void
N0ctOSUsersViewStep::scanAvailableApplications()
{
    QMap<QString, QString> entries;
    m_applicationPaths.clear();
    m_applicationMimeTypes.clear();

    auto readDirectory = [this, &entries](const QString& directory)
    {
        QDir dir(directory);
        const QFileInfoList files = dir.entryInfoList(
            {QStringLiteral("*.desktop")}, QDir::Files | QDir::Readable, QDir::Name);

        for (const QFileInfo& file : files)
        {
            const QString desktopId = file.fileName();
            if ((desktopId == QStringLiteral("chromium.desktop")
                    && !m_selectedApplications.contains(QStringLiteral("chromium")))
                || (desktopId == QStringLiteral("firefox.desktop")
                    && !m_selectedApplications.contains(QStringLiteral("firefox")))
                || entries.contains(desktopId))
            {
                continue;
            }

            QSettings settings(file.absoluteFilePath(), QSettings::IniFormat);
            settings.beginGroup(QStringLiteral("Desktop Entry"));
            const QString type = settings.value(QStringLiteral("Type"), QStringLiteral("Application")).toString();
            const bool hidden = settings.value(QStringLiteral("Hidden"), false).toBool();
            const bool noDisplay = settings.value(QStringLiteral("NoDisplay"), false).toBool();
            const QString name = settings.value(QStringLiteral("Name")).toString().trimmed();
            const QString tryExec = settings.value(QStringLiteral("TryExec")).toString().trimmed();
            const QString execLine = settings.value(QStringLiteral("Exec")).toString().trimmed();
            const QString mimeLine = settings.value(QStringLiteral("MimeType")).toString();
            settings.endGroup();

            QString executable = tryExec;
            if (executable.isEmpty())
            {
                const QStringList command = QProcess::splitCommand(execLine);
                if (!command.isEmpty())
                {
                    executable = command.first();
                }
            }

            bool executableAvailable = false;
            if (!executable.isEmpty())
            {
                if (m_installMode)
                {
                    const auto* system = Calamares::System::instance();
                    if (system)
                    {
                        const QString targetExecutable = QFileInfo(executable).isAbsolute()
                            ? system->targetPath(executable)
                            : system->targetPath(QStringLiteral("/usr/bin/") + executable);
                        executableAvailable = QFileInfo(targetExecutable).isExecutable();
                    }
                }
                else
                {
                    executableAvailable = QFileInfo(executable).isAbsolute()
                        ? QFileInfo(executable).isExecutable()
                        : !QStandardPaths::findExecutable(executable).isEmpty();
                }
            }

            if (type == QStringLiteral("Application") && !hidden && !noDisplay
                && !name.isEmpty() && executableAvailable)
            {
                QStringList mimeTypes = mimeLine.split(QLatin1Char(';'), Qt::SkipEmptyParts);
                entries.insert(desktopId, name);
                m_applicationPaths.insert(desktopId, file.absoluteFilePath());
                m_applicationMimeTypes.insert(desktopId, mimeTypes);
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

    const auto addPendingBrowser = [this, &entries](const QString& id, const QString& name)
    {
        if (!m_selectedApplications.contains(id))
        {
            return;
        }
        const QString desktopId = id + QStringLiteral(".desktop");
        if (!entries.contains(desktopId))
        {
            entries.insert(desktopId, name + tr(" (will install)"));
            m_applicationMimeTypes.insert(desktopId, {
                QStringLiteral("x-scheme-handler/http"),
                QStringLiteral("x-scheme-handler/https"),
                QStringLiteral("text/html")
            });
        }
    };
    addPendingBrowser(QStringLiteral("chromium"), QStringLiteral("Chromium"));
    addPendingBrowser(QStringLiteral("firefox"), QStringLiteral("Firefox"));

    m_availableApplications.clear();
    m_availableApplications.append(QVariantMap{
        {QStringLiteral("desktopId"), QString()},
        {QStringLiteral("name"), tr("Use system default")},
        {QStringLiteral("mimeTypes"), QStringList{}}
    });
    for (auto it = entries.cbegin(); it != entries.cend(); ++it)
    {
        m_availableApplications.append(QVariantMap{
            {QStringLiteral("desktopId"), it.key()},
            {QStringLiteral("name"), it.value()},
            {QStringLiteral("mimeTypes"), m_applicationMimeTypes.value(it.key())}
        });
    }

    std::stable_sort(m_availableApplications.begin(), m_availableApplications.end(),
        [](const QVariant& left, const QVariant& right)
        {
            const QString leftId = left.toMap().value(QStringLiteral("desktopId")).toString();
            const QString rightId = right.toMap().value(QStringLiteral("desktopId")).toString();
            if (leftId.isEmpty()) return true;
            if (rightId.isEmpty()) return false;
            return QString::localeAwareCompare(
                left.toMap().value(QStringLiteral("name")).toString().toCaseFolded(),
                right.toMap().value(QStringLiteral("name")).toString().toCaseFolded()) < 0;
        });
    emit availableApplicationsChanged();
}

QVariantList
N0ctOSUsersViewStep::applicationsForPreference(const QString& preferenceId) const
{
    QStringList acceptedTypes;
    for (const MimeChoice& choice : MIME_CHOICES)
    {
        if (preferenceId == QString::fromLatin1(choice.id))
        {
            acceptedTypes = QString::fromLatin1(choice.types).split(QLatin1Char(';'), Qt::SkipEmptyParts);
            break;
        }
    }
    if (acceptedTypes.isEmpty())
    {
        return {};
    }

    QVariantList result;
    for (const QVariant& item : m_availableApplications)
    {
        const QVariantMap application = item.toMap();
        const QString desktopId = application.value(QStringLiteral("desktopId")).toString();
        if (desktopId.isEmpty() || !m_relevantOptionsOnly)
        {
            result.append(item);
            continue;
        }

        const QStringList supported = m_applicationMimeTypes.value(
            desktopId, application.value(QStringLiteral("mimeTypes")).toStringList());
        const QStringList groupTypes = acceptedTypes;
        const QString selectedDesktop = m_currentDefaults.value(groupTypes.value(0)).toString();
        const bool relevant = desktopId == selectedDesktop || std::any_of(
            acceptedTypes.cbegin(), acceptedTypes.cend(),
            [&supported](const QString& mime) { return supported.contains(mime); });
        if (relevant)
        {
            result.append(item);
        }
    }
    return result;
}

QVariantList
N0ctOSUsersViewStep::browserOptions() const
{
    QVariantList result;
    const QStringList ids{QStringLiteral("chromium"), QStringLiteral("firefox")};
    const QStringList labels{QStringLiteral("Chromium"), QStringLiteral("Firefox")};
    for (int i = 0; i < ids.size(); ++i)
    {
        const QString& id = ids.at(i);
        const bool installed = m_installedApplications.contains(id);
        const bool selected = m_selectedApplications.contains(id);
        const auto* manager = Calamares::ViewManager::instance();
        const bool beforeExecution = !manager || !manager->postExecutionNavigation();
        const bool required = m_installMode
            && beforeExecution
            && id == QStringLiteral("chromium");
        result.append(QVariantMap{
            {QStringLiteral("id"), id},
            {QStringLiteral("label"), labels.at(i)},
            {QStringLiteral("installed"), installed},
            {QStringLiteral("selected"), selected},
            {QStringLiteral("required"), required},
            {QStringLiteral("willInstall"), selected && !installed}
        });
    }
    return result;
}

void
N0ctOSUsersViewStep::setBrowserSelected(const QString& applicationId, bool selected)
{
    if (applicationId != QStringLiteral("chromium")
        && applicationId != QStringLiteral("firefox"))
    {
        return;
    }
    if (!m_installMode && !m_canManageOthers)
    {
        return;
    }
    const auto* manager = Calamares::ViewManager::instance();
    if (m_installMode
        && (!manager || !manager->postExecutionNavigation())
        && applicationId == QStringLiteral("chromium")
        && !selected)
    {
        return;
    }

    if (selected && !m_selectedApplications.contains(applicationId))
    {
        m_selectedApplications.append(applicationId);
    }
    else if (!selected)
    {
        m_selectedApplications.removeAll(applicationId);
    }

    scanAvailableApplications();

    const QString removedDesktop = applicationId + QStringLiteral(".desktop");
    bool wasDefaultBrowser = false;
    for (const MimeChoice& choice : MIME_CHOICES)
    {
        if (QString::fromLatin1(choice.id) != QStringLiteral("browser"))
        {
            continue;
        }
        const QStringList mimeTypes = QString::fromLatin1(choice.types)
            .split(QLatin1Char(';'), Qt::SkipEmptyParts);
        for (const QString& mimeType : mimeTypes)
        {
            if (m_currentDefaults.value(mimeType).toString() == removedDesktop)
            {
                wasDefaultBrowser = true;
                break;
            }
        }
    }
    if (!selected && wasDefaultBrowser)
    {
        const QString fallback = m_selectedApplications.contains(QStringLiteral("chromium"))
            ? QStringLiteral("chromium.desktop")
            : (m_selectedApplications.contains(QStringLiteral("firefox"))
                ? QStringLiteral("firefox.desktop") : QString());
        setDefaultApplication(QStringLiteral("browser"), fallback);
    }

    rebuildPreferenceRows();
    emit browserOptionsChanged();
}

void
N0ctOSUsersViewStep::setRelevantOptionsOnly(bool enabled)
{
    if (m_relevantOptionsOnly == enabled)
    {
        return;
    }
    m_relevantOptionsOnly = enabled;
    emit preferenceRowsChanged();
}

void
N0ctOSUsersViewStep::rebuildPreferenceRows()
{
    m_preferenceRows.clear();
    const int selectionKey = m_installMode ? -1 : m_selectedUid;

    for (const MimeChoice& choice : MIME_CHOICES)
    {
        const QStringList mimeTypes = QString::fromLatin1(choice.types)
            .split(QLatin1Char(';'), Qt::SkipEmptyParts);
        const QString primaryMime = mimeTypes.isEmpty() ? QString() : mimeTypes.first();
        QString desktopId = m_currentDefaults.value(primaryMime).toString();

        const auto pending = m_changesByUid.constFind(selectionKey);
        if (pending != m_changesByUid.cend() && pending->contains(primaryMime))
        {
            desktopId = pending->value(primaryMime).toString();
        }

        m_preferenceRows.append(QVariantMap{
            {QStringLiteral("id"), QString::fromLatin1(choice.id)},
            {QStringLiteral("label"), tr(choice.label)},
            {QStringLiteral("mimeTypes"), mimeTypes},
            {QStringLiteral("desktopId"), desktopId}
        });
    }

    emit preferenceRowsChanged();
}

void
N0ctOSUsersViewStep::setDefaultApplication(const QString& preferenceId, const QString& desktopId)
{
    const MimeChoice* selectedChoice = nullptr;
    for (const MimeChoice& choice : MIME_CHOICES)
    {
        if (preferenceId == QString::fromLatin1(choice.id))
        {
            selectedChoice = &choice;
            break;
        }
    }

    if (!selectedChoice || (m_installMode ? m_installUsername.isEmpty() : m_selectedUid < 0))
    {
        return;
    }

    if (!desktopId.isEmpty())
    {
        if (!DESKTOP_ID_RX.match(desktopId).hasMatch())
        {
            return;
        }

        const auto applications = applicationsForPreference(preferenceId);
        const bool available = std::any_of(
            applications.cbegin(), applications.cend(),
            [&desktopId](const QVariant& application)
            {
                return application.toMap().value(QStringLiteral("desktopId")).toString() == desktopId;
            });
        if (!available)
        {
            return;
        }
    }

    const int selectionKey = m_installMode ? -1 : m_selectedUid;
    const QStringList mimeTypes = QString::fromLatin1(selectedChoice->types)
        .split(QLatin1Char(';'), Qt::SkipEmptyParts);
    for (const QString& mimeType : mimeTypes)
    {
        m_changesByUid[selectionKey].insert(
            mimeType, desktopId.isEmpty() ? QVariant() : QVariant(desktopId));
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

    if (m_postInstallQueueActive)
    {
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
    const bool browserChanges = m_selectedApplications != m_installedApplications;
    if (!m_installMode && browserChanges && !m_canManageOthers)
    {
        setErrorMessage(tr("Administrator privileges are required to install or remove browsers."));
        setStatus(tr("Browser package changes need administrator privileges."), true);
        return false;
    }
    if (changes.isEmpty() && !browserChanges)
    {
        setStatus(tr("There are no application-default or browser changes to apply."), true);
        return false;
    }

    if (m_installMode)
    {
        if (m_installUsername.trimmed().isEmpty())
        {
            setStatus(tr("Create the primary account before applying its application defaults."), false);
            return false;
        }

        const auto* viewManager = Calamares::ViewManager::instance();
        if (!viewManager || !viewManager->postExecutionNavigation())
        {
            // Before installation, changes are staged and included in the
            // normal execution job queue after the primary account is created.
            m_preferencesApplyRequested = true;
            setStatus(tr("Chromium and selected browser packages, plus application defaults, are staged for %1.")
                          .arg(m_installUsername.toHtmlEscaped()), true);
            emit browserOptionsChanged();
            return true;
        }

        Calamares::JobQueue* queue = Calamares::JobQueue::instance();
        if (!queue || queue->isRunning())
        {
            setErrorMessage(tr("The system setup job queue is not available."));
            setStatus(tr("Could not apply changes to the completed installation."), true);
            return false;
        }

        QStringList applicationsToAdd;
        QStringList applicationsToRemove;
        for (const QString& id : m_selectedApplications)
        {
            if (!m_installedApplications.contains(id))
            {
                applicationsToAdd.append(id);
            }
        }
        for (const QString& id : m_installedApplications)
        {
            if (!m_selectedApplications.contains(id))
            {
                applicationsToRemove.append(id);
            }
        }

        Calamares::JobList jobs;
        jobs.append(Calamares::job_ptr(
            new N0ctOSPreferencesJob(
                m_setupExecutable,
                -1,
                changes,
                applicationsToAdd,
                applicationsToRemove,
                true,
                m_installUsername)));

        QObject::disconnect(m_postInstallQueueFinishedConnection);
        QObject::disconnect(m_postInstallQueueFailedConnection);
        m_postInstallQueueActive = true;
        m_postInstallQueueFailed = false;
        m_applying = true;
        emit applyingChanged();
        setErrorMessage(QString{});
        setStatus(tr("Applying browser packages and XDG defaults to the installed system…"), false);

        m_postInstallQueueFailedConnection = connect(
            queue, &Calamares::JobQueue::failed, this,
            [this](const QString& message, const QString& details)
            {
                m_postInstallQueueFailed = true;
                setErrorMessage(details.isEmpty() ? message : details);
                setStatus(message, true);
            });

        m_postInstallQueueFinishedConnection = connect(
            queue, &Calamares::JobQueue::finished, this,
            [this]()
            {
                QObject::disconnect(m_postInstallQueueFinishedConnection);
                QObject::disconnect(m_postInstallQueueFailedConnection);
                m_postInstallQueueActive = false;
                m_applying = false;
                emit applyingChanged();

                if (m_postInstallQueueFailed)
                {
                    setStatus(tr("Some changes could not be applied. Review the error above and try again."), true);
                    emit pendingApplyFinished(false, m_statusMessage);
                    return;
                }

                m_changesByUid.remove(-1);
                if (!refreshInstallTargetState())
                {
                    setStatus(tr("Changes were applied, but the installed browser state could not be re-verified. Review the error above."), true);
                    emit pendingApplyFinished(false, m_statusMessage);
                    return;
                }
                setErrorMessage(QString{});
                setStatus(tr("Browser packages and XDG defaults were applied successfully."), true);
                emit preferenceRowsChanged();
                emit browserOptionsChanged();
                emit pendingApplyFinished(true, m_statusMessage);
            });

        queue->enqueue(100, jobs);
        queue->start();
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
    QStringList applicationsToAdd;
    QStringList applicationsToRemove;
    for (const QString& id : m_selectedApplications)
    {
        if (!m_installedApplications.contains(id))
        {
            applicationsToAdd.append(id);
        }
    }
    for (const QString& id : m_installedApplications)
    {
        if (!m_selectedApplications.contains(id))
        {
            applicationsToRemove.append(id);
        }
    }
    QJsonArray addArray;
    for (const QString& id : applicationsToAdd) addArray.append(id);
    QJsonArray removeArray;
    for (const QString& id : applicationsToRemove) removeArray.append(id);
    const QJsonObject systemAdd = addArray.isEmpty()
        ? QJsonObject{}
        : QJsonObject{{QStringLiteral("applications"), addArray}};
    const QJsonObject systemRemove = removeArray.isEmpty()
        ? QJsonObject{}
        : QJsonObject{{QStringLiteral("applications"), removeArray}};
    const QJsonObject system{
        {QStringLiteral("add"), systemAdd},
        {QStringLiteral("remove"), systemRemove}
    };
    const QJsonObject templateObject{
        {QStringLiteral("schema_version"), 1},
        {QStringLiteral("system"), system},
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
            this, [this, process, changes, selectionKey, templatePath, browserChanges](int exitCode, QProcess::ExitStatus exitStatus)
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

        bool inventoryAvailable = false;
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

            QJsonObject inventory;
            QString inventoryError;
            if (m_canManageOthers
                && runJsonCommand(
                    {QStringLiteral("reconcile"), QStringLiteral("applications"), QStringLiteral("--json")},
                    &inventory, &inventoryError))
            {
                inventoryAvailable = inventory.value(QStringLiteral("available")).toBool();
            }
            if (!inventoryAvailable)
            {
                inventory = QJsonObject{};
                if (runJsonCommand(
                        {QStringLiteral("detect"), QStringLiteral("applications"), QStringLiteral("--json")},
                        &inventory, &inventoryError))
                {
                    inventoryAvailable = inventory.value(QStringLiteral("available")).toBool();
                }
            }

            if (inventoryAvailable)
            {
                m_installedApplications.clear();
                for (const QJsonValue& component : inventory.value(QStringLiteral("components")).toArray())
                {
                    if (component.isString())
                    {
                        m_installedApplications.append(component.toString());
                    }
                }
                m_selectedApplications = m_installedApplications;
            }

            if (browserChanges && !inventoryAvailable)
            {
                setErrorMessage(tr("Browser packages changed, but their installed state could not be verified: %1")
                                    .arg(inventoryError));
                setStatus(tr("Browser package changes could not be verified. Review the error above."), true);
            }
            else
            {
                setErrorMessage(QString{});
                setStatus(browserChanges
                              ? tr("Application defaults and browser packages applied successfully.")
                              : tr("Application defaults applied successfully."),
                          true);
            }

            scanAvailableApplications();
            rebuildPreferenceRows();
            emit browserOptionsChanged();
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
            const bool succeeded = exitStatus == QProcess::NormalExit
                && exitCode == 0
                && (!browserChanges || inventoryAvailable);
            m_bulkApplyInProgress = false;
            emit pendingApplyFinished(
                succeeded,
                succeeded
                    ? tr("Application defaults and browser packages applied successfully.")
                    : tr("Changes could not be fully verified. Review the error shown on the page."));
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
N0ctOSUsersViewStep::clearDefaultApplication(const QString& preferenceId)
{
    setDefaultApplication(preferenceId, QString());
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
        const QVariantMap changes = m_changesByUid.value(-1);
        QStringList applicationsToAdd;
        QStringList applicationsToRemove;
        for (const QString& id : m_selectedApplications)
        {
            if (!m_installedApplications.contains(id))
            {
                applicationsToAdd.append(id);
            }
        }
        for (const QString& id : m_installedApplications)
        {
            if (!m_selectedApplications.contains(id))
            {
                applicationsToRemove.append(id);
            }
        }
        if (!changes.isEmpty() || !applicationsToAdd.isEmpty() || !applicationsToRemove.isEmpty())
        {
            result.append(Calamares::job_ptr(
                new N0ctOSPreferencesJob(
                    m_setupExecutable,
                    -1,
                    changes,
                    applicationsToAdd,
                    applicationsToRemove,
                    true,
                    m_installUsername)));
        }
    }
    return result;
}

bool
N0ctOSUsersViewStep::preferencesHaveChanges() const
{
    const int selectionKey = m_installMode ? -1 : m_selectedUid;
    return !m_changesByUid.value(selectionKey).isEmpty()
        || m_selectedApplications != m_installedApplications;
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
