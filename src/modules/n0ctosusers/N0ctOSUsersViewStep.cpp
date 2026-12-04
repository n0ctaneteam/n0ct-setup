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
#include <QDir>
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
        bool administrator
    )
        : m_executable(std::move(executable))
        , m_username(std::move(username))
        , m_fullName(std::move(fullName))
        , m_shell(std::move(shell))
        , m_password(std::move(password))
        , m_administrator(administrator)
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
        QStringList arguments{
            QStringLiteral("user-create"),
            QStringLiteral("--username"), m_username,
            QStringLiteral("--full-name"), m_fullName,
            QStringLiteral("--shell"), m_shell,
            QStringLiteral("--json")
        };
        if (m_administrator)
        {
            arguments.append(QStringLiteral("--administrator"));
        }

        QProcess process;
        process.setProgram(m_executable);
        process.setArguments(arguments);
        process.start();

        if (!process.waitForStarted(3000))
        {
            m_password.fill(QChar(0));
            return Calamares::JobResult::error(
                QCoreApplication::translate("N0ctOSCreateUserJob", "Could not start n0ct-setup."),
                process.errorString());
        }

        QByteArray secret = m_password.toUtf8();
        m_password.fill(QChar(0));
        const qint64 expectedPasswordBytes = secret.size();
        const qint64 passwordBytesWritten = process.write(secret);
        const qint64 newlineBytesWritten = process.write("\n", 1);
        secret.fill('\0');
        process.closeWriteChannel();

        if (passwordBytesWritten != expectedPasswordBytes || newlineBytesWritten != 1)
        {
            process.kill();
            process.waitForFinished();
            return Calamares::JobResult::error(
                QCoreApplication::translate(
                    "N0ctOSCreateUserJob", "Could not send the new account credentials to n0ct-setup."),
                process.errorString());
        }

        if (!process.waitForFinished(30000))
        {
            process.kill();
            process.waitForFinished();
            return Calamares::JobResult::error(
                QCoreApplication::translate(
                    "N0ctOSCreateUserJob", "Account creation timed out."),
                process.errorString());
        }

        if (process.exitStatus() != QProcess::NormalExit || process.exitCode() != 0)
        {
            QString details = QString::fromLocal8Bit(process.readAllStandardError()).trimmed();
            if (details.isEmpty())
            {
                details = QCoreApplication::translate(
                    "N0ctOSCreateUserJob", "n0ct-setup exited with status %1.")
                              .arg(process.exitCode());
            }
            return Calamares::JobResult::error(
                QCoreApplication::translate("N0ctOSCreateUserJob", "Could not create the local account."),
                details);
        }

        QJsonParseError parseError;
        const QJsonDocument output = QJsonDocument::fromJson(
            process.readAllStandardOutput(), &parseError );
        if (parseError.error != QJsonParseError::NoError || !output.isObject()
            || !output.object().value(QStringLiteral("created")).toBool()
            || output.object().value(QStringLiteral("username")).toString() != m_username)
        {
            return Calamares::JobResult::error(
                QCoreApplication::translate(
                    "N0ctOSCreateUserJob", "n0ct-setup returned an invalid account-creation result."),
                parseError.errorString());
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
}

QString
N0ctOSUsersViewStep::pageTitle() const
{
    return m_pageId == QStringLiteral("accounts") ? tr("Accounts") : tr("Apps");
}

QString
N0ctOSUsersViewStep::pageSubtitle() const
{
    return m_pageId == QStringLiteral("accounts")
        ? tr("Create and manage local accounts and their access.")
        : tr("Choose default applications and open the N0ctOS app manager.");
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
        return m_statusMessage;
    }

    return m_statusMessage + QStringLiteral("<br/><b>")
        + tr("Pending changes:").toHtmlEscaped()
        + QStringLiteral("</b><br/>")
        + pending.join(QStringLiteral("<br/>"));
}

bool
N0ctOSUsersViewStep::isNextEnabled() const
{
    return m_ready;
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
    if (m_installMode)
    {
        auto* storage = Calamares::JobQueue::instance()->globalStorage();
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
            setStatus(tr("Choose application defaults for %1. They will be saved after the account is created.")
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

    if (!m_installMode)
    {
        reloadAccounts();
    }
    else
    {
        setStatus(tr("Waiting for the account details from the Accounts step…"), false);
    }
    Calamares::QmlViewStep::setConfigurationMap(configurationMap);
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
    m_availableShells.clear();
    const QJsonArray availableShells = response.value(QStringLiteral("available_shells")).toArray();
    for (const QJsonValue& value : availableShells)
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
    emit availableShellsChanged();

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
            {QStringLiteral("isCurrent"), account.value(QStringLiteral("is_current")).toBool()}
        });
    }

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
        const QVariantMap account = row.toMap();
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
    if (!m_canManageOthers)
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
                  ? tr("Edit defaults for the selected local account. Changes are applied when you continue.")
                  : tr("Edit your application defaults. Changes are applied when you continue."),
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
            if (!executable.isEmpty() && QProcess::startDetached(executable, command))
            {
                setStatus(tr("Opened %1.").arg(desktopId), true);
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

    if (!QProcess::startDetached(executable, {}))
    {
        setStatus(tr("Could not open the N0ctOS app manager."), m_ready);
        return false;
    }

    setStatus(tr("Opened the N0ctOS app manager."), true);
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
            m_pendingAdministrator
        )));
        m_pendingPassword.fill(QChar(0));
        m_accountCreationJobCreated = true;
    }

    for (auto it = m_changesByUid.cbegin(); it != m_changesByUid.cend(); ++it)
    {
        if (!it.value().isEmpty())
        {
            const bool applyToInstallTarget = m_installMode && it.key() == -1;
            result.append(Calamares::job_ptr(
                new N0ctOSPreferencesJob(
                    m_setupExecutable,
                    it.key(),
                    it.value(),
                    applyToInstallTarget,
                    applyToInstallTarget ? m_installUsername : QString())));
        }
    }
    return result;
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
