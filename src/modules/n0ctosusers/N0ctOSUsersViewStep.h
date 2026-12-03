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

#include <QMap>
#include <QVariantList>
#include <QVariantMap>
#include <QStringList>

class QJsonObject;

class PLUGINDLLEXPORT N0ctOSUsersViewStep : public Calamares::QmlViewStep
{
    Q_OBJECT

    Q_PROPERTY(QVariantList accounts READ accounts NOTIFY accountsChanged)
    Q_PROPERTY(QVariantList availableApplications READ availableApplications NOTIFY availableApplicationsChanged)
    Q_PROPERTY(QVariantList availableShells READ availableShells NOTIFY availableShellsChanged)
    Q_PROPERTY(bool accountCreationPending READ accountCreationPending NOTIFY accountCreationChanged)
    Q_PROPERTY(QVariantList preferenceRows READ preferenceRows NOTIFY preferenceRowsChanged)
    Q_PROPERTY(int selectedUid READ selectedUid NOTIFY selectedAccountChanged)
    Q_PROPERTY(int selectedAccountIndex READ selectedAccountIndex NOTIFY selectedAccountChanged)
    Q_PROPERTY(bool canManageOthers READ canManageOthers NOTIFY accountsChanged)
    Q_PROPERTY(bool ready READ ready NOTIFY readyChanged)
    Q_PROPERTY(QString statusMessage READ statusMessage NOTIFY statusMessageChanged)

public:
    explicit N0ctOSUsersViewStep(QObject* parent = nullptr);
    ~N0ctOSUsersViewStep() override;

    QString prettyName() const override;
    QString prettyStatus() const override;

    bool isNextEnabled() const override;
    bool isBackEnabled() const override;
    bool isAtBeginning() const override;
    bool isAtEnd() const override;

    Calamares::JobList jobs() const override;
    void setConfigurationMap(const QVariantMap& configurationMap) override;

    QVariantList accounts() const { return m_accounts; }
    QVariantList availableApplications() const { return m_availableApplications; }
    QVariantList availableShells() const { return m_availableShells; }
    bool accountCreationPending() const { return m_accountCreationPending; }
    QVariantList preferenceRows() const { return m_preferenceRows; }
    int selectedUid() const { return m_selectedUid; }
    int selectedAccountIndex() const;
    bool canManageOthers() const { return m_canManageOthers; }
    bool ready() const { return m_ready; }
    QString statusMessage() const { return m_statusMessage; }

    Q_INVOKABLE void selectAccount(int uid);
    Q_INVOKABLE void setDefaultApplication(const QString& mimeType, const QString& desktopId);
    Q_INVOKABLE void clearDefaultApplication(const QString& mimeType);
    Q_INVOKABLE void reloadAccounts();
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
    void accountsChanged();
    void availableApplicationsChanged();
    void availableShellsChanged();
    void accountCreationChanged();
    void preferenceRowsChanged();
    void selectedAccountChanged();
    void readyChanged();
    void statusMessageChanged();

private:
    bool runJsonCommand(const QStringList& arguments, QJsonObject* result, QString* error) const;
    void loadSelectedPreferences();
    void scanAvailableApplications();
    void rebuildPreferenceRows();
    void setStatus(const QString& message, bool ready);

    QString m_setupExecutable;
    QVariantList m_accounts;
    QVariantList m_availableApplications;
    QVariantList m_availableShells;
    QVariantList m_preferenceRows;
    QVariantMap m_currentDefaults;
    QMap<int, QVariantMap> m_changesByUid;
    QString m_pendingUsername;
    QString m_pendingFullName;
    QString m_pendingShell;
    mutable QString m_pendingPassword;
    bool m_pendingAdministrator = false;
    bool m_accountCreationPending = false;
    mutable bool m_accountCreationJobCreated = false;
    int m_selectedUid = -1;
    bool m_canManageOthers = false;
    bool m_ready = false;
    QString m_statusMessage;
};

CALAMARES_PLUGIN_FACTORY_DECLARATION(N0ctOSUsersViewStepFactory)

#endif
