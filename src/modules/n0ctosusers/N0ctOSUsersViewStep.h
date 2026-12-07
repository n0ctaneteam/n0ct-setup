/* === This file is part of N0ctOS - <https://n0ctaneteam.github.io> ===
 *
 *   SPDX-License-Identifier: GPL-3.0-or-later
 *
 */

#ifndef N0CTOS_USERS_VIEW_STEP_H
#define N0CTOS_USERS_VIEW_STEP_H

#include "DllMacro.h"
#include "utils/PluginFactory.h"
#include "viewpages/QmlViewStep.h"

#include <QByteArray>
#include <QMap>
#include <QMetaObject>
#include <QVariantList>
#include <QVariantMap>
#include <QStringList>

class QJsonObject;
class QProcess;

class PLUGINDLLEXPORT N0ctOSUsersViewStep : public Calamares::QmlViewStep
{
    Q_OBJECT

    Q_PROPERTY(QVariantList accounts READ accounts NOTIFY accountsChanged)
    Q_PROPERTY(QVariantMap selectedAccount READ selectedAccount NOTIFY selectedAccountChanged)
    Q_PROPERTY(QString pageId READ pageId NOTIFY pageChanged)
    Q_PROPERTY(QString pageTitle READ pageTitle NOTIFY pageChanged)
    Q_PROPERTY(QString pageSubtitle READ pageSubtitle NOTIFY pageChanged)
    Q_PROPERTY(QString pageIcon READ pageIcon NOTIFY pageChanged)
    Q_PROPERTY(bool installMode READ installMode CONSTANT)
    Q_PROPERTY(QString installUsername READ installUsername NOTIFY statusMessageChanged)
    Q_PROPERTY(QVariantList availableApplications READ availableApplications NOTIFY availableApplicationsChanged)
    Q_PROPERTY(QVariantList availableShells READ availableShells NOTIFY availableShellsChanged)
    Q_PROPERTY(bool accountCreationPending READ accountCreationPending NOTIFY accountCreationChanged)
    Q_PROPERTY(QVariantList preferenceRows READ preferenceRows NOTIFY preferenceRowsChanged)
    Q_PROPERTY(QVariantList browserOptions READ browserOptions NOTIFY browserOptionsChanged)
    Q_PROPERTY(bool relevantOptionsOnly READ relevantOptionsOnly WRITE setRelevantOptionsOnly NOTIFY preferenceRowsChanged)
    Q_PROPERTY(int selectedUid READ selectedUid NOTIFY selectedAccountChanged)
    Q_PROPERTY(int selectedAccountIndex READ selectedAccountIndex NOTIFY selectedAccountChanged)
    Q_PROPERTY(bool canManageOthers READ canManageOthers NOTIFY accountsChanged)
    Q_PROPERTY(bool ready READ ready NOTIFY readyChanged)
    Q_PROPERTY(bool applying READ applying NOTIFY applyingChanged)
    Q_PROPERTY(bool preferencesHaveChanges READ preferencesHaveChanges NOTIFY preferenceRowsChanged)
    Q_PROPERTY(QString statusMessage READ statusMessage NOTIFY statusMessageChanged)
    Q_PROPERTY(QString errorMessage READ errorMessage NOTIFY errorMessageChanged)

public:
    explicit N0ctOSUsersViewStep(QObject* parent = nullptr);
    ~N0ctOSUsersViewStep() override;

    QString prettyName() const override;
    QString prettyStatus() const override;
    void onActivate() override;

    bool isNextEnabled() const override;
    bool isBackEnabled() const override;
    bool isAtBeginning() const override;
    bool isAtEnd() const override;
    bool shouldValidateBeforeExecution() const override;

    Calamares::JobList jobs() const override;
    void setConfigurationMap(const QVariantMap& configurationMap) override;

    QVariantList accounts() const { return m_accounts; }
    QVariantMap selectedAccount() const;
    QVariantList availableApplications() const { return m_availableApplications; }
    QVariantList availableShells() const { return m_availableShells; }
    bool accountCreationPending() const { return m_accountCreationPending; }
    QVariantList preferenceRows() const { return m_preferenceRows; }
    QVariantList browserOptions() const;
    bool relevantOptionsOnly() const { return m_relevantOptionsOnly; }
    int selectedUid() const { return m_selectedUid; }
    int selectedAccountIndex() const;
    bool canManageOthers() const { return m_canManageOthers; }
    QString pageId() const { return m_pageId; }
    QString pageTitle() const;
    QString pageSubtitle() const;
    QString pageIcon() const;
    bool installMode() const { return m_installMode; }
    QString installUsername() const { return m_installUsername; }
    bool ready() const { return m_ready; }
    bool applying() const { return m_applying; }
    bool preferencesHaveChanges() const;
    QString statusMessage() const { return m_statusMessage; }
    QString errorMessage() const { return m_errorMessage; }

    Q_INVOKABLE void selectAccount(int uid);
    Q_INVOKABLE void setDefaultApplication(const QString& mimeType, const QString& desktopId);
    Q_INVOKABLE void clearDefaultApplication(const QString& preferenceId);
    Q_INVOKABLE QVariantList applicationsForPreference(const QString& preferenceId) const;
    Q_INVOKABLE void setBrowserSelected(const QString& applicationId, bool selected);
    Q_INVOKABLE void setRelevantOptionsOnly(bool enabled);
    Q_INVOKABLE bool openAppManager();
    Q_INVOKABLE void reloadAccounts();
    Q_INVOKABLE bool applyPreferences();
    Q_INVOKABLE void applyPendingChanges();
    Q_INVOKABLE bool applyAccountChanges(
        const QString& fullName, const QString& shell, const QString& password, bool administrator);
    Q_INVOKABLE bool deleteSelectedAccount();
    Q_INVOKABLE bool queueAccountCreation(
        const QString& username,
        const QString& fullName,
        const QString& shell,
        const QString& password,
        bool administrator
    );

protected:
    QObject* getConfig() override { return this; }

Q_SIGNALS:
    void pageChanged();
    void accountsChanged();
    void availableApplicationsChanged();
    void availableShellsChanged();
    void accountCreationChanged();
    void preferenceRowsChanged();
    void browserOptionsChanged();
    void selectedAccountChanged();
    void readyChanged();
    void applyingChanged();
    void statusMessageChanged();
    void errorMessageChanged();
    void pendingApplyFinished(bool success, const QString& message);

private:
    bool runJsonCommand(const QStringList& arguments, QJsonObject* result, QString* error) const;
    void loadSelectedPreferences();
    void refreshInstallTargetState();
    void loadAvailableShells();
    void scanAvailableApplications();
    void rebuildPreferenceRows();
    void setStatus(const QString& message, bool ready);
    void setErrorMessage(const QString& message);

    QString m_setupExecutable;
    QString m_appManagerCommand = QStringLiteral("shelly");
    QString m_pageId = QStringLiteral("apps");
    QString m_installUsername;
    QVariantList m_accounts;
    QVariantList m_availableApplications;
    QVariantList m_availableShells;
    QVariantList m_preferenceRows;
    QVariantMap m_currentDefaults;
    QMap<QString, QString> m_applicationPaths;
    QMap<QString, QStringList> m_applicationMimeTypes;
    QStringList m_installedApplications;
    QStringList m_selectedApplications;
    QString m_inventoryNotice;
    QMap<int, QVariantMap> m_changesByUid;
    QString m_pendingUsername;
    QString m_pendingFullName;
    QString m_pendingShell;
    mutable QString m_pendingPassword;
    bool m_pendingAdministrator = false;
    bool m_installMode = false;
    bool m_accountCreationPending = false;
    bool m_preferencesApplyRequested = false;
    bool m_relevantOptionsOnly = true;
    bool m_postInstallQueueActive = false;
    bool m_postInstallQueueFailed = false;
    bool m_installTargetSynchronized = false;
    QMetaObject::Connection m_postInstallQueueFinishedConnection;
    QMetaObject::Connection m_postInstallQueueFailedConnection;
    mutable bool m_accountCreationJobCreated = false;
    int m_selectedUid = -1;
    bool m_canManageOthers = false;
    bool m_ready = false;
    bool m_applying = false;
    bool m_bulkApplyInProgress = false;
    QProcess* m_preferencesProcess = nullptr;
    QString m_preferencesTemporaryPath;
    QByteArray m_preferencesOutput;
    QByteArray m_preferencesError;
    QString m_statusMessage;
    QString m_errorMessage;
};

CALAMARES_PLUGIN_FACTORY_DECLARATION(N0ctOSUsersViewStepFactory)

#endif
