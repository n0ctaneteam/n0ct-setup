/* === This file is part of N0ctOS - <https://n0ctaneteam.github.io> ===
 *
 *   SPDX-License-Identifier: GPL-3.0-or-later
 *
 */

#include "N0ctOSUsersViewStep.h"

#include "Job.h"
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

#include <pwd.h>
#include <algorithm>
#include <utility>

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
    { "audio/mpeg", "MP3 audio" }
};

const QRegularExpression DESKTOP_ID_RX(
    QStringLiteral("^[A-Za-z0-9_.+-]+\\.desktop$"));

class N0ctOSPreferencesJob final : public Calamares::Job
{
public:
    N0ctOSPreferencesJob(QString executable, int targetUid, QVariantMap changes)
        : m_executable(std::move(executable))
        , m_targetUid(targetUid)
        , m_changes(std::move(changes))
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
}

QString
N0ctOSUsersViewStep::prettyName() const
{
    return tr("Accounts & Defaults");
}

QString
N0ctOSUsersViewStep::prettyStatus() const
{
    return m_statusMessage;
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
    const QString configuredExecutable = Calamares::getString(
        configurationMap, QStringLiteral("setupExecutable"));
    if (!configuredExecutable.isEmpty())
    {
        m_setupExecutable = configuredExecutable;
    }

    reloadAccounts();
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

    auto readDirectory = [&entries](const QString& directory)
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
            }
        }
    };

    struct passwd* account = getpwuid(static_cast<uid_t>(m_selectedUid));
    if (account && account->pw_dir)
    {
        readDirectory(QDir(QString::fromLocal8Bit(account->pw_dir))
                          .filePath(QStringLiteral(".local/share/applications")));
    }
    readDirectory(QStringLiteral("/usr/local/share/applications"));
    readDirectory(QStringLiteral("/usr/share/applications"));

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

    for (const MimeChoice& choice : MIME_CHOICES)
    {
        const QString mimeType = QString::fromLatin1(choice.type);
        QVariantMap row{
            {QStringLiteral("mimeType"), mimeType},
            {QStringLiteral("label"), tr(choice.label)},
            {QStringLiteral("desktopId"), m_currentDefaults.value(mimeType)}
        };

        const auto pending = m_changesByUid.constFind(m_selectedUid);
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

    if (!knownMime || m_selectedUid < 0)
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

    m_changesByUid[m_selectedUid].insert(mimeType, desktopId.isEmpty() ? QVariant() : QVariant(desktopId));
    rebuildPreferenceRows();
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
    for (auto it = m_changesByUid.cbegin(); it != m_changesByUid.cend(); ++it)
    {
        if (!it.value().isEmpty())
        {
            result.append(Calamares::job_ptr(
                new N0ctOSPreferencesJob(m_setupExecutable, it.key(), it.value())));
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
