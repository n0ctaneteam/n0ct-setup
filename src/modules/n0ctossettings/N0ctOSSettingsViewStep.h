/* === N0ctOS Setup ===
 *
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#ifndef N0CTOS_SETTINGS_VIEW_STEP_H
#define N0CTOS_SETTINGS_VIEW_STEP_H

#include "DllMacro.h"
#include "utils/PluginFactory.h"
#include "viewpages/QmlViewStep.h"

#include <QByteArray>
#include <QMap>
#include <QJsonObject>
#include <QStringList>
#include <QVariantList>
#include <QVariantMap>

#include <functional>

class QJsonObject;
class QProcess;
class QTimer;

class PLUGINDLLEXPORT N0ctOSSettingsViewStep : public Calamares::QmlViewStep
{
    Q_OBJECT

    Q_PROPERTY(QVariantList domains READ domains NOTIFY settingsChanged)
    Q_PROPERTY(QVariantList services READ services NOTIFY servicesChanged)
    Q_PROPERTY(QVariantMap selectedService READ selectedService NOTIFY servicesChanged)
    Q_PROPERTY(bool serviceDetailLoading READ serviceDetailLoading NOTIFY servicesChanged)
    Q_PROPERTY(bool serviceActionRunning READ serviceActionRunning NOTIFY statusChanged)
    Q_PROPERTY(QVariantList environmentProfiles READ environmentProfiles NOTIFY settingsChanged)
    Q_PROPERTY(int environmentPendingCount READ environmentPendingCount NOTIFY settingsChanged)
    Q_PROPERTY(QVariantList availableGreeters READ availableGreeters NOTIFY settingsChanged)
    Q_PROPERTY(QString defaultGreeter READ defaultGreeter NOTIFY settingsChanged)
    Q_PROPERTY(bool sessionHasChanges READ sessionHasChanges NOTIFY settingsChanged)
    Q_PROPERTY(QVariantList powerBatteries READ powerBatteries NOTIFY inventoryChanged)
    Q_PROPERTY(QVariantList powerThresholdBatteries READ powerThresholdBatteries NOTIFY inventoryChanged)
    Q_PROPERTY(QVariantList powerConservationBatteries READ powerConservationBatteries NOTIFY inventoryChanged)
    Q_PROPERTY(QVariantMap powerCapabilities READ powerCapabilities NOTIFY inventoryChanged)
    Q_PROPERTY(QVariantMap powerSettings READ powerSettings NOTIFY settingsChanged)
    Q_PROPERTY(bool powerHasChanges READ powerHasChanges NOTIFY settingsChanged)
    Q_PROPERTY(QVariantMap zramInventory READ zramInventory NOTIFY inventoryChanged)
    Q_PROPERTY(QVariantMap zramSettings READ zramSettings NOTIFY settingsChanged)
    Q_PROPERTY(bool zramEnabled READ zramEnabled NOTIFY settingsChanged)
    Q_PROPERTY(bool zramHasChanges READ zramHasChanges NOTIFY settingsChanged)
    Q_PROPERTY(bool applying READ applying NOTIFY statusChanged)
    Q_PROPERTY(QVariantList kernels READ kernels NOTIFY settingsChanged)
    Q_PROPERTY(QVariantList hardwareDevices READ hardwareDevices NOTIFY inventoryChanged)
    Q_PROPERTY(QVariantList hardwareRecommendations READ hardwareRecommendations NOTIFY inventoryChanged)
    Q_PROPERTY(QVariantMap hardwareSummary READ hardwareSummary NOTIFY inventoryChanged)
    Q_PROPERTY(QVariantList hardwareCards READ hardwareCards NOTIFY inventoryChanged)
    Q_PROPERTY(QStringList customKernels READ customKernels NOTIFY inventoryChanged)
    Q_PROPERTY(QString mode READ mode CONSTANT)
    Q_PROPERTY(QString pageId READ pageId NOTIFY pageChanged)
    Q_PROPERTY(QString pageTitle READ pageTitle NOTIFY pageChanged)
    Q_PROPERTY(QString pageSubtitle READ pageSubtitle NOTIFY pageChanged)
    Q_PROPERTY(QString pageIcon READ pageIcon NOTIFY pageChanged)
    Q_PROPERTY(QString profile READ profile WRITE setProfile NOTIFY settingsChanged)
    Q_PROPERTY(QString hardwareMode READ hardwareMode WRITE setHardwareMode NOTIFY settingsChanged)
    Q_PROPERTY(QString statusMessage READ statusMessage NOTIFY statusChanged)
    Q_PROPERTY(QString errorMessage READ errorMessage NOTIFY statusChanged)
    Q_PROPERTY(bool ready READ ready NOTIFY statusChanged)

public:
    explicit N0ctOSSettingsViewStep(QObject* parent = nullptr);
    ~N0ctOSSettingsViewStep() override = default;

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

    QVariantList domains() const;
    QVariantList services() const { return m_services; }
    QVariantMap selectedService() const { return m_selectedService; }
    bool serviceDetailLoading() const { return m_serviceDetailLoading; }
    bool serviceActionRunning() const { return m_serviceActionRunning; }
    QVariantList environmentProfiles() const;
    int environmentPendingCount() const;
    QVariantList availableGreeters() const;
    QString defaultGreeter() const { return m_defaultGreeter; }
    bool sessionHasChanges() const;
    QVariantList powerBatteries() const;
    QVariantList powerThresholdBatteries() const;
    QVariantList powerConservationBatteries() const;
    QVariantMap powerCapabilities() const { return m_powerCapabilities; }
    QVariantMap powerSettings() const { return m_powerSettings; }
    bool powerHasChanges() const;
    QVariantMap zramInventory() const { return m_zramInventory; }
    QVariantMap zramSettings() const { return m_zramSettings; }
    bool zramEnabled() const;
    bool zramHasChanges() const;
    bool applying() const { return m_applying; }
    QVariantList kernels() const;
    QVariantList hardwareDevices() const { return m_hardwareDevices; }
    QVariantList hardwareRecommendations() const { return m_hardwareRecommendations; }
    QVariantMap hardwareSummary() const { return m_hardwareSummary; }
    QVariantList hardwareCards() const;
    QStringList customKernels() const { return m_customKernels; }
    QString mode() const { return m_mode; }
    QString pageId() const { return m_pageId; }
    QString pageTitle() const;
    QString pageSubtitle() const;
    QString pageIcon() const;
    QString profile() const { return m_profile; }
    QString hardwareMode() const { return m_hardwareMode; }
    QString statusMessage() const { return m_statusMessage; }
    QString errorMessage() const { return m_errorMessage; }
    bool ready() const { return m_ready; }

    Q_INVOKABLE bool optionSelected(const QString& domain, const QString& option) const;
    Q_INVOKABLE void loadServices();
    Q_INVOKABLE void inspectService(const QString& unit);
    Q_INVOKABLE bool applyServiceAction(const QString& unit, const QString& action);
    Q_INVOKABLE void setEnvironmentComponentSelected(
        const QString& profileId, const QString& componentId, bool selected);
    Q_INVOKABLE void setEnvironmentSetting(
        const QString& profileId, const QString& settingId, const QVariant& value);
    Q_INVOKABLE bool applyEnvironmentChanges();
    Q_INVOKABLE bool applySessionChanges();
    Q_INVOKABLE void setDefaultGreeter(const QString& greeter);
    Q_INVOKABLE bool applyPowerChanges();
    Q_INVOKABLE bool applyZramChanges(bool applyNow);
    Q_INVOKABLE bool confirmAndApplyZramChanges();
    Q_INVOKABLE bool confirmDriverChoice(const QString& cardId, const QString& profileId);
    Q_INVOKABLE void applyPendingChanges();
    Q_INVOKABLE void setZramEnabled(bool enabled);
    Q_INVOKABLE void setZramPreset(const QString& preset);
    Q_INVOKABLE void setZramCustomSize(const QString& mode, int percent, int mib);
    Q_INVOKABLE void setZramAlgorithm(const QString& algorithm);
    Q_INVOKABLE void setZramSwapPriority(int priority);
    Q_INVOKABLE void refreshZramInventory();
    Q_INVOKABLE void setPowerProfile(const QString& profile);
    Q_INVOKABLE void setPowerBatteryRange(const QString& batteryId, int start, int end);
    Q_INVOKABLE void setPowerConservationMode(const QString& batteryId, bool enabled);
    Q_INVOKABLE void setPowerCpuGovernor(const QString& governor);
    Q_INVOKABLE void setPowerCpuEpp(const QString& epp);
    Q_INVOKABLE void setPowerMaxPerformance(int percentage);
    Q_INVOKABLE void setOptionSelected(const QString& domain, const QString& option, bool selected);
    Q_INVOKABLE void setKernelSelected(const QString& kernel, bool selected);
    Q_INVOKABLE void setKernelHeaders(const QString& kernel, bool enabled);
    Q_INVOKABLE void setProfile(const QString& profile);
    Q_INVOKABLE void setHardwareMode(const QString& mode);
    Q_INVOKABLE bool applyDriverChoice(const QString& cardId, const QString& profileId);
    Q_INVOKABLE bool updateDriver(const QString& cardId);

protected:
    QObject* getConfig() override { return this; }

Q_SIGNALS:
    void pageChanged();
    void settingsChanged();
    void servicesChanged();
    void inventoryChanged();
    void statusChanged();
    void pendingApplyFinished(bool success, const QString& message);

private:
    using JsonCallback = std::function<void(bool, QJsonObject, QString)>;

    void runJsonCommandAsync(const QStringList& arguments, JsonCallback callback);
    void loadPageData();
    void loadBackendData();
    void loadHardwareData();
    void loadPowerData();
    void loadZramInventory(bool refreshStatus = false);
    void syncZramGlobalStorage();
    void saveZramGlobalStorage();
    bool startBackgroundApply(const QJsonObject& settingsTemplate, const QString& successMessage);
    void loadCatalog(const QJsonObject& catalog);
    void loadInstalledState(const QJsonObject& status);
    void loadHardware(const QJsonObject& hardware);
    void runNextDriverUpdate();
    void loadKernels(const QJsonObject& kernels);
    QJsonObject buildTemplate() const;
    void setStatus(const QString& message, bool ready);
    void setErrorMessage(const QString& message);

    QString m_setupExecutable;
    QString m_mode = QStringLiteral("install");
    QString m_pageId = QStringLiteral("advanced");
    QString m_profile = QStringLiteral("recommended");
    QString m_hardwareMode = QStringLiteral("auto");
    QString m_defaultGreeter;
    QString m_originalDefaultGreeter;
    QString m_queuedDefaultGreeter;
    QString m_statusMessage;
    QString m_errorMessage;
    QString m_reconciliationNotice;
    QVariantList m_services;
    QVariantMap m_selectedService;
    bool m_serviceDetailLoading = false;
    bool m_serviceActionRunning = false;
    bool m_ready = false;
    bool m_applying = false;
    bool m_bulkApplyInProgress = false;
    bool m_kernelInventoryLoaded = false;
    bool m_hasSavedKernelSelection = false;
    bool m_hasSavedHeaderSelection = false;

    QVariantList m_domainRows;
    QVariantList m_environmentProfileRows;
    QVariantMap m_environmentSettings;
    QVariantMap m_originalEnvironmentSettings;
    QVariantMap m_queuedEnvironmentSettings;
    QVariantList m_powerBatteries;
    QVariantMap m_powerCapabilities;
    QVariantMap m_powerSettings;
    QVariantMap m_originalPowerSettings;
    QVariantMap m_zramInventory;
    QVariantMap m_zramSettings;
    QVariantMap m_originalZramSettings;
    QJsonObject m_zramQueuedTemplate;
    bool m_zramSettingsLoaded = false;
    bool m_zramRefreshInFlight = false;
    bool m_zramApplyRequested = false;
    mutable bool m_zramJobCreated = false;
    QJsonObject m_powerQueuedTemplate;
    QJsonObject m_sessionsQueuedTemplate;
    bool m_powerApplyRequested = false;
    bool m_sessionsApplyRequested = false;
    mutable bool m_powerJobCreated = false;
    mutable bool m_sessionsJobCreated = false;
    QProcess* m_applyProcess = nullptr;
    QProcess* m_loadProcess = nullptr;
    QTimer* m_powerRefreshTimer = nullptr;
    bool m_powerRefreshInFlight = false;
    bool m_powerProfileEdited = false;
    quint64 m_loadGeneration = 0;
    QString m_applyTemporaryPath;
    QByteArray m_applyOutput;
    QByteArray m_applyError;
    QString m_applySuccessMessage;
    QStringList m_environmentQueuedSelections;
    QMap<QString, QStringList> m_sessionsQueuedSelections;
    QStringList m_initialEnvironmentSelections;
    QJsonObject m_environmentQueuedTemplate;
    bool m_environmentApplyRequested = false;
    mutable bool m_environmentJobCreated = false;
    QVariantList m_kernelRows;
    QVariantList m_hardwareDevices;
    QVariantList m_hardwareRecommendations;
    QVariantMap m_hardwareSummary;
    QVariantList m_hardwareCards;
    QVariantMap m_driverSelections;
    QStringList m_driverUpdateQueue;
    QProcess* m_driverUpdateProcess = nullptr;
    QStringList m_customKernels;

    QMap<QString, QStringList> m_originalSelections;
    QMap<QString, QStringList> m_selectedSelections;
    QStringList m_installedKernels;
    QStringList m_selectedKernels;
    QStringList m_installedHeaders;
    QStringList m_selectedHeaders;
    QVariantMap m_savedSettings;
};

CALAMARES_PLUGIN_FACTORY_DECLARATION(N0ctOSSettingsViewStepFactory)

#endif
