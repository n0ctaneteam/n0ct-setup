/* === This file is part of Calamares - <https://calamares.io> ===
 *
 *   SPDX-FileCopyrightText: 2020 Adriaan de Groot <groot@kde.org>
 *   SPDX-License-Identifier: GPL-3.0-or-later
 *
 *   Calamares is Free Software: see the License-Identifier above.
 *
 */

#include "Config.h"

#include "SetTimezoneJob.h"

#include "GlobalStorage.h"
#include "JobQueue.h"
#include "Settings.h"
#include "locale/Global.h"
#include "locale/Translation.h"
#include "modulesystem/ModuleManager.h"
#include "network/Manager.h"
#include "utils/Logger.h"
#include "utils/Variant.h"

#include <QFile>
#include <QJsonDocument>
#include <QJsonObject>
#include <QProcess>
#include <QStandardPaths>
#include <QStringList>
#include <QTimeZone>

#include <unistd.h>

/** @brief Load supported locale keys
 *
 * If i18n/SUPPORTED exists, read the lines from that and return those
 * as supported locales; otherwise, try the file at @p localeGenPath
 * and get lines from that. Failing both, try the output of `locale -a`.
 *
 * This gives us a list of locale identifiers (e.g. en_US.UTF-8), which
 * are not particularly human-readable.
 *
 * Only UTF-8 locales are returned (even if the system claims to support
 * other, non-UTF-8, locales).
 */
static QStringList
loadLocales( const QString& localeGenPath )
{
    Logger::Once o;
    QStringList localeGenLines;

    // Some distros come with a meaningfully commented and easy to parse locale.gen,
    // and others ship a separate file /usr/share/i18n/SUPPORTED with a clean list of
    // supported locales. We first try that one, and if it doesn't exist, we fall back
    // to parsing the lines from locale.gen
    localeGenLines.clear();
    QFile supported( "/usr/share/i18n/SUPPORTED" );
    QByteArray ba;

    if ( supported.exists() && supported.open( QIODevice::ReadOnly | QIODevice::Text ) )
    {
        cDebug() << o << "Loading locales from" << supported.fileName();
        ba = supported.readAll();
        supported.close();

        const auto lines = ba.split( '\n' );
        for ( const QByteArray& line : lines )
        {
            localeGenLines.append( QString::fromLatin1( line.simplified() ) );
        }
    }
    else
    {
        QFile localeGen( localeGenPath );
        if ( localeGen.open( QIODevice::ReadOnly | QIODevice::Text ) )
        {
            cDebug() << o << "Loading locales from" << localeGenPath;
            ba = localeGen.readAll();
            localeGen.close();
        }
        else
        {
            cWarning() << "Cannot open file" << localeGenPath
                       << ". Assuming the supported languages are already built into "
                          "the locale archive.";
            QProcess localeA;
            localeA.start( "locale", QStringList() << "-a" );
            localeA.waitForFinished();
            ba = localeA.readAllStandardOutput();
        }
        const auto lines = ba.split( '\n' );
        for ( const QByteArray& line : lines )
        {
            if ( line.startsWith( "## " ) || line.startsWith( "# " ) || line.simplified() == "#" )
            {
                continue;
            }

            QString lineString = QString::fromLatin1( line.simplified() );
            if ( lineString.startsWith( "#" ) )
            {
                lineString.remove( '#' );
            }
            lineString = lineString.simplified();

            if ( lineString.isEmpty() )
            {
                continue;
            }

            localeGenLines.append( lineString );
        }
    }

    if ( localeGenLines.isEmpty() )
    {
        cWarning() << "cannot acquire a list of available locales."
                   << "The locale and localecfg modules will be broken as long as this "
                      "system does not provide"
                   << "\n\t  "
                   << "* a well-formed" << supported.fileName() << "\n\tOR"
                   << "* a well-formed"
                   << ( localeGenPath.isEmpty() ? QLatin1String( "/etc/locale.gen" ) : localeGenPath ) << "\n\tOR"
                   << "* a complete pre-compiled locale-gen database which allows complete locale -a output.";
        return localeGenLines;  // something went wrong and there's nothing we can do about it.
    }
    else
    {
        cDebug() << o << "Read" << localeGenLines.length() << "lines";
    }

    // Assuming we have a list of supported locales, we usually only want UTF-8 ones
    // because it's not 1995.
    auto notUtf8 = []( const QString& s )
    { return !s.contains( "UTF-8", Qt::CaseInsensitive ) && !s.contains( "utf8", Qt::CaseInsensitive ); };
    auto it = std::remove_if( localeGenLines.begin(), localeGenLines.end(), notUtf8 );
    localeGenLines.erase( it, localeGenLines.end() );

    // We strip " UTF-8" from "en_US.UTF-8 UTF-8" because it's redundant redundant.
    // Also simplify whitespace.
    auto unredundant = []( QString& s )
    {
        if ( s.endsWith( " UTF-8" ) )
        {
            s.chop( 6 );
        }
        s = s.simplified();
    };
    std::for_each( localeGenLines.begin(), localeGenLines.end(), unredundant );
    cDebug() << o << "After filtering" << localeGenLines.length() << "lines";

    return localeGenLines;
}

static bool
updateGSLocation( Calamares::GlobalStorage* gs, const Calamares::Locale::TimeZoneData* location )
{
    const QString regionKey = QStringLiteral( "locationRegion" );
    const QString zoneKey = QStringLiteral( "locationZone" );

    if ( !location )
    {
        if ( gs->contains( regionKey ) || gs->contains( zoneKey ) )
        {
            gs->remove( regionKey );
            gs->remove( zoneKey );
            return true;
        }
        return false;
    }

    // Update the GS region and zone (and possibly the live timezone)
    bool locationChanged
        = ( location->region() != gs->value( regionKey ) ) || ( location->zone() != gs->value( zoneKey ) );

    gs->insert( regionKey, location->region() );
    gs->insert( zoneKey, location->zone() );

    return locationChanged;
}

static void
updateGSLocale( Calamares::GlobalStorage* gs, const LocaleConfiguration& locale )
{
    Calamares::Locale::insertGS( *gs, locale.toMap(), Calamares::Locale::InsertMode::Overwrite );
}

Config::Config( QObject* parent )
    : QObject( parent )
    , m_regionModel( std::make_unique< Calamares::Locale::RegionsModel >() )
    , m_zonesModel( std::make_unique< Calamares::Locale::ZonesModel >() )
    , m_regionalZonesModel( std::make_unique< Calamares::Locale::RegionalZonesModel >( m_zonesModel.get() ) )
{
    // Slightly unusual: connect to our *own* signals. Wherever the language
    // or the location is changed, these signals are emitted, so hook up to
    // them to update global storage accordingly. This simplifies code:
    // we don't need to call an update-GS method, or introduce an intermediate
    // update-thing-and-GS method. And everywhere where we **do** change
    // language or location, we already emit the signal.
    connect( this,
             &Config::currentLanguageCodeChanged,
             [ & ]()
             {
                 auto* gs = Calamares::JobQueue::instance()->globalStorage();
                 gs->insert( "locale", m_selectedLocaleConfiguration.toBcp47() );
             } );

    connect( this,
             &Config::currentLCCodeChanged,
             [ & ]() { updateGSLocale( Calamares::JobQueue::instance()->globalStorage(), localeConfiguration() ); } );

    connect( this,
             &Config::currentLocationChanged,
             [ & ]()
             {
                 const bool locationChanged
                     = updateGSLocation( Calamares::JobQueue::instance()->globalStorage(), currentLocation() );

                 if ( locationChanged && m_adjustLiveTimezone && ::geteuid() == 0 )
                 {
                     QProcess::execute( "timedatectl",  // depends on systemd
                                        { "set-timezone", currentTimezoneCode() } );
                 }

                 emit currentTimezoneCodeChanged( currentTimezoneCode() );
                 emit currentTimezoneNameChanged( currentTimezoneName() );
             } );

    auto prettyStatusNotify = [ & ]() { emit prettyStatusChanged( prettyStatus() ); };
    connect( this, &Config::currentLanguageStatusChanged, prettyStatusNotify );
    connect( this, &Config::currentLCStatusChanged, prettyStatusNotify );
    connect( this, &Config::currentLocationStatusChanged, prettyStatusNotify );
}

Config::~Config() {}

void
Config::setCurrentLocation()
{
    if ( !m_currentLocation && m_startingTimezone.isValid() )
    {
        setCurrentLocation( m_startingTimezone );
    }
    if ( !m_selectedLocaleConfiguration.explicit_lang )
    {
        auto newLocale = automaticLocaleConfiguration();
        setLanguage( newLocale.language() );
    }
}

void
Config::setCurrentLocation( const QString& regionzone )
{
    auto r = Calamares::GeoIP::splitTZString( regionzone );
    if ( r.isValid() )
    {
        setCurrentLocation( r );
    }
}

void
Config::setCurrentLocation( const Calamares::GeoIP::RegionZonePair& tz )
{
    setCurrentLocation( tz.region(), tz.zone() );
}

void
Config::setCurrentLocation( const QString& regionName, const QString& zoneName )
{
    using namespace Calamares::Locale;
    auto* zone = m_zonesModel->find( regionName, zoneName );
    if ( zone )
    {
        setCurrentLocation( zone );
    }
    else
    {
        // Never silently fall back to the North American timezone.
        setCurrentLocation( QStringLiteral( "Asia" ), QStringLiteral( "Kolkata" ) );
    }
}

void
Config::setCurrentLocationExplicitly( const QString& regionzone )
{
    m_userSelectedLocation = true;
    m_geoIPPending = false;
    m_geoIPResolved = true;
    setCurrentLocation( regionzone );
}

void
Config::setCurrentLocationExplicitly( const QString& region, const QString& zone )
{
    m_userSelectedLocation = true;
    m_geoIPPending = false;
    m_geoIPResolved = true;
    setCurrentLocation( region, zone );
}

void
Config::setCurrentLocationExplicitly( const Calamares::Locale::TimeZoneData* location )
{
    m_userSelectedLocation = true;
    m_geoIPPending = false;
    m_geoIPResolved = true;
    setCurrentLocation( location );
}

void
Config::setCurrentLocation( const Calamares::Locale::TimeZoneData* location )
{
    const bool updateLocation = ( location != m_currentLocation );
    if ( updateLocation )
    {
        m_currentLocation = location;
    }

    // lang should be always be updated
    auto newLocale = automaticLocaleConfiguration();
    if ( !m_selectedLocaleConfiguration.explicit_lang )
    {
        setLanguage( newLocale.language() );
    }

    if ( updateLocation )
    {
        if ( !m_selectedLocaleConfiguration.explicit_lc )
        {
            m_selectedLocaleConfiguration.lc_ctype = newLocale.lc_ctype;
            m_selectedLocaleConfiguration.lc_numeric = newLocale.lc_numeric;
            m_selectedLocaleConfiguration.lc_time = newLocale.lc_time;
            m_selectedLocaleConfiguration.lc_collate = newLocale.lc_collate;
            m_selectedLocaleConfiguration.lc_monetary = newLocale.lc_monetary;
            m_selectedLocaleConfiguration.lc_messages = newLocale.lc_messages;
            m_selectedLocaleConfiguration.lc_paper = newLocale.lc_paper;
            m_selectedLocaleConfiguration.lc_name = newLocale.lc_name;
            m_selectedLocaleConfiguration.lc_address = newLocale.lc_address;
            m_selectedLocaleConfiguration.lc_telephone = newLocale.lc_telephone;
            m_selectedLocaleConfiguration.lc_measurement = newLocale.lc_measurement;
            m_selectedLocaleConfiguration.lc_identification = newLocale.lc_identification;

            emit currentLCStatusChanged( currentLCStatus() );
        }
        emit currentLocationChanged( m_currentLocation );
        // Other signals come from the LocationChanged signal
    }
}

LocaleConfiguration
Config::automaticLocaleConfiguration() const
{
    // Special case: no location has been set at **all**
    if ( !currentLocation() )
    {
        return LocaleConfiguration();
    }

    auto* gs = Calamares::JobQueue::instance()->globalStorage();
    QString lang = Calamares::Locale::readGS( *gs, QStringLiteral( "LANG" ) );
    if ( lang.isEmpty() )
    {
        lang = QLocale().name();
    }
    return LocaleConfiguration::fromLanguageAndLocation( lang, supportedLocales(), currentLocation()->country() );
}

LocaleConfiguration
Config::localeConfiguration() const
{
    return m_selectedLocaleConfiguration.isEmpty() ? automaticLocaleConfiguration() : m_selectedLocaleConfiguration;
}

void
Config::setLanguageExplicitly( const QString& language )
{
    m_selectedLocaleConfiguration.explicit_lang = true;
    setLanguage( language );
}

void
Config::setLanguage( const QString& language )
{
    if ( language != m_selectedLocaleConfiguration.language() )
    {
        m_selectedLocaleConfiguration.setLanguage( language );

        emit currentLanguageStatusChanged( currentLanguageStatus() );
        emit currentLanguageCodeChanged( currentLanguageCode() );
    }
}

void
Config::setLCLocaleExplicitly( const QString& locale )
{
    // TODO: improve the granularity of this setting.
    m_selectedLocaleConfiguration.lc_ctype = locale;
    m_selectedLocaleConfiguration.lc_numeric = locale;
    m_selectedLocaleConfiguration.lc_time = locale;
    m_selectedLocaleConfiguration.lc_collate = locale;
    m_selectedLocaleConfiguration.lc_monetary = locale;
    m_selectedLocaleConfiguration.lc_messages = locale;
    m_selectedLocaleConfiguration.lc_paper = locale;
    m_selectedLocaleConfiguration.lc_name = locale;
    m_selectedLocaleConfiguration.lc_address = locale;
    m_selectedLocaleConfiguration.lc_telephone = locale;
    m_selectedLocaleConfiguration.lc_measurement = locale;
    m_selectedLocaleConfiguration.lc_identification = locale;
    m_selectedLocaleConfiguration.explicit_lc = true;

    emit currentLCStatusChanged( currentLCStatus() );
    emit currentLCCodeChanged( currentLCCode() );
}

QString
Config::currentLocationStatus() const
{
    if ( m_currentLocation )
    {
        return tr( "Set timezone to %1.", "@action" ).arg( currentTimezoneName() );
    }
    return QString();
}

QString
Config::currentTimezoneCode() const
{
    if ( m_currentLocation )
    {
        return m_currentLocation->region() + '/' + m_currentLocation->zone();
    }
    return QString();
}

QString
Config::currentTimezoneName() const
{
    if ( m_currentLocation )
    {
        return m_regionModel->translated( m_currentLocation->region() ) + '/' + m_currentLocation->translated();
    }
    return QString();
}

static inline QString
localeLabel( const QString& s )
{
    using Calamares::Locale::Translation;

    Translation lang( { s }, Translation::LabelFormat::AlwaysWithCountry );
    return lang.label();
}

QString
Config::currentLanguageStatus() const
{
    return tr( "The system language will be set to %1.", "@info" )
        .arg( localeLabel( m_selectedLocaleConfiguration.language() ) );
}

QString
Config::currentLCStatus() const
{
    return tr( "The numbers and dates locale will be set to %1.", "@info" )
        .arg( localeLabel( m_selectedLocaleConfiguration.lc_numeric ) );
}

QString
Config::prettyStatus() const
{
    QStringList changes;
    const LocaleConfiguration desired = localeConfiguration();
    const auto currentLocale = desired.toMap();

    if ( !m_hasSummaryOriginalSystemSettings
        || currentTimezoneCode() != m_summaryOriginalSystemTimezone )
    {
        const QString timezone = currentTimezoneName();
        if ( !timezone.isEmpty() )
        {
            changes.append( tr( "Time zone: %1", "@info" ).arg( timezone.toHtmlEscaped() ) );
        }
    }

    const QString language = desired.language();
    const QString previousLanguage = m_summaryOriginalSystemLocale.value( QStringLiteral( "LANG" ) ).toString();
    if ( !m_hasSummaryOriginalSystemSettings || previousLanguage != currentLocale.value( QStringLiteral( "LANG" ) ) )
    {
        changes.append( tr( "System language: %1", "@info" )
                            .arg( localeLabel( language ).toHtmlEscaped() ) );
    }

    const QString dateLocale = desired.lc_time;
    const QString numberLocale = desired.lc_numeric;
    const QString previousDateLocale = m_summaryOriginalSystemLocale.value( QStringLiteral( "LC_TIME" ) ).toString();
    const QString previousNumberLocale = m_summaryOriginalSystemLocale.value( QStringLiteral( "LC_NUMERIC" ) ).toString();
    const bool dateChanged = !m_hasSummaryOriginalSystemSettings || previousDateLocale != dateLocale;
    const bool numberChanged = !m_hasSummaryOriginalSystemSettings || previousNumberLocale != numberLocale;

    if ( dateChanged && numberChanged && dateLocale == numberLocale )
    {
        changes.append( tr( "Dates and numbers: %1", "@info" )
                            .arg( localeLabel( dateLocale ).toHtmlEscaped() ) );
    }
    else
    {
        if ( dateChanged )
        {
            changes.append( tr( "Date formats: %1", "@info" )
                                .arg( localeLabel( dateLocale ).toHtmlEscaped() ) );
        }
        if ( numberChanged )
        {
            changes.append( tr( "Number formats: %1", "@info" )
                                .arg( localeLabel( numberLocale ).toHtmlEscaped() ) );
        }
    }

    return changes.join( QStringLiteral( "<br/>" ) );
}

static inline void
getLocaleGenLines( const QVariantMap& configurationMap, QStringList& localeGenLines )
{
    QString localeGenPath = Calamares::getString( configurationMap, "localeGenPath" );
    if ( localeGenPath.isEmpty() )
    {
        localeGenPath = QStringLiteral( "/etc/locale.gen" );
    }
    localeGenLines = loadLocales( localeGenPath );
}

static inline void
getAdjustLiveTimezone( const QVariantMap& configurationMap, bool& adjustLiveTimezone )
{
    const bool targetInstall = Calamares::Settings::instance()
        && Calamares::Settings::instance()->doChroot();
    adjustLiveTimezone
        = Calamares::getBool( configurationMap, "adjustLiveTimezone", targetInstall );
#ifdef DEBUG_TIMEZONES
    if ( adjustLiveTimezone )
    {
        cWarning() << "Turning off live-timezone adjustments because debugging is on.";
        adjustLiveTimezone = false;
    }
#endif
#ifdef __FreeBSD__
    if ( adjustLiveTimezone )
    {
        cWarning() << "Turning off live-timezone adjustments on FreeBSD.";
        adjustLiveTimezone = false;
    }
#endif
}

static inline void
getStartingTimezone( const QVariantMap& configurationMap, Calamares::GeoIP::RegionZonePair& startingTimezone )
{
    QString region = Calamares::getString( configurationMap, "region" );
    QString zone = Calamares::getString( configurationMap, "zone" );
    if ( region.isEmpty() || zone.isEmpty() )
    {
        // Last-resort internal default, used only when persisted settings and GeoIP fail.
        region = QStringLiteral( "Asia" );
        zone = QStringLiteral( "Kolkata" );
    }
    startingTimezone = Calamares::GeoIP::RegionZonePair( region, zone );
}

static inline void
getGeoIP( const QVariantMap& configurationMap, std::unique_ptr< Calamares::GeoIP::Handler >& geoip )
{
    bool ok = false;
    QVariantMap map = Calamares::getSubMap( configurationMap, "geoip", ok );
    if ( ok )
    {
        QString url = Calamares::getString( map, "url" );
        QString style = Calamares::getString( map, "style" );
        QString selector = Calamares::getString( map, "selector" );

        geoip = std::make_unique< Calamares::GeoIP::Handler >( style, url, selector );
        if ( !geoip->isValid() )
        {
            cWarning() << "GeoIP Style" << style << "is not recognized.";
        }
    }
}

bool
Config::loadSavedSystemLocaleSettings()
{
    if ( !Calamares::Settings::instance() || Calamares::Settings::instance()->doChroot() )
    {
        return false;
    }

    QFile configFile( QStringLiteral( "/usr/share/N0ctOS/local/data/system.json" ) );
    if ( !configFile.open( QIODevice::ReadOnly | QIODevice::Text ) )
    {
        cDebug() << "No saved N0ctOS system locale settings found.";
        return false;
    }

    QJsonParseError parseError;
    const QJsonDocument document = QJsonDocument::fromJson( configFile.readAll(), &parseError );
    if ( parseError.error != QJsonParseError::NoError || !document.isObject() )
    {
        cWarning() << "Could not parse N0ctOS system.json locale settings:" << parseError.errorString();
        return false;
    }

    const QJsonObject settings = document.object().value( QStringLiteral( "settings" ) ).toObject();
    const QString timezone = settings.value( QStringLiteral( "timezone" ) ).toString();
    const QJsonObject locale = settings.value( QStringLiteral( "locale" ) ).toObject();
    const QString lang = locale.value( QStringLiteral( "LANG" ) ).toString();
    const auto timezoneParts = Calamares::GeoIP::splitTZString( timezone );
    if ( !timezoneParts.isValid() || lang.isEmpty() )
    {
        cWarning() << "N0ctOS system.json has incomplete locale/timezone settings.";
        return false;
    }

    if ( !m_zonesModel->find( timezoneParts.region(), timezoneParts.zone() ) )
    {
        cWarning() << "Saved N0ctOS timezone is not in the installed timezone database:" << timezone;
        return false;
    }

    const QString formats = locale.value( QStringLiteral( "LC_NUMERIC" ) ).toString( lang );
    m_selectedLocaleConfiguration = LocaleConfiguration( lang, formats );
    m_selectedLocaleConfiguration.explicit_lang = true;
    m_selectedLocaleConfiguration.explicit_lc = true;
    m_selectedLocaleConfiguration.lc_ctype = locale.value( QStringLiteral( "LC_CTYPE" ) ).toString( lang );
    m_selectedLocaleConfiguration.lc_numeric = formats;
    m_selectedLocaleConfiguration.lc_time = locale.value( QStringLiteral( "LC_TIME" ) ).toString( formats );
    m_selectedLocaleConfiguration.lc_collate = locale.value( QStringLiteral( "LC_COLLATE" ) ).toString( lang );
    m_selectedLocaleConfiguration.lc_monetary = locale.value( QStringLiteral( "LC_MONETARY" ) ).toString( formats );
    m_selectedLocaleConfiguration.lc_messages = locale.value( QStringLiteral( "LC_MESSAGES" ) ).toString( lang );
    m_selectedLocaleConfiguration.lc_paper = locale.value( QStringLiteral( "LC_PAPER" ) ).toString( formats );
    m_selectedLocaleConfiguration.lc_name = locale.value( QStringLiteral( "LC_NAME" ) ).toString( formats );
    m_selectedLocaleConfiguration.lc_address = locale.value( QStringLiteral( "LC_ADDRESS" ) ).toString( formats );
    m_selectedLocaleConfiguration.lc_telephone = locale.value( QStringLiteral( "LC_TELEPHONE" ) ).toString( formats );
    m_selectedLocaleConfiguration.lc_measurement = locale.value( QStringLiteral( "LC_MEASUREMENT" ) ).toString( formats );
    m_selectedLocaleConfiguration.lc_identification = locale.value( QStringLiteral( "LC_IDENTIFICATION" ) ).toString( formats );

    m_startingTimezone = timezoneParts;
    m_originalSystemTimezone = timezone;
    m_originalSystemLocale.clear();
    const auto normalizedLocale = m_selectedLocaleConfiguration.toMap();
    for ( auto it = normalizedLocale.cbegin(); it != normalizedLocale.cend(); ++it )
    {
        m_originalSystemLocale.insert( it.key(), it.value() );
    }
    m_hasPersistedLocaleSettings = true;
    m_summaryOriginalSystemTimezone = timezone;
    m_summaryOriginalSystemLocale = m_originalSystemLocale;
    m_hasSummaryOriginalSystemSettings = true;
    cDebug() << "Loaded persisted N0ctOS locale and timezone:" << lang << timezone;
    return true;
}

bool
Config::applyCurrentSettingsToSystem( bool force )
{
    if ( !Calamares::Settings::instance() || Calamares::Settings::instance()->doChroot() )
    {
        return true;  // Fresh install applies settings to its target in localecfg.
    }
    if ( ::geteuid() != 0 )
    {
        cWarning() << "Skipping system locale reconciliation: administrator privileges are required.";
        return false;
    }

    const QString executable = QStandardPaths::findExecutable( QStringLiteral( "n0ct-setup" ) );
    if ( executable.isEmpty() )
    {
        cWarning() << "Cannot reconcile system locale: n0ct-setup is not in PATH.";
        return false;
    }

    QVariantMap localeMap;
    const auto localeValues = localeConfiguration().toMap();
    for ( auto it = localeValues.cbegin(); it != localeValues.cend(); ++it )
    {
        localeMap.insert( it.key(), it.value() );
    }
    const QJsonObject locale = QJsonObject::fromVariantMap( localeMap );
    const QString timezone = currentTimezoneCode();
    if ( timezone.isEmpty() )
    {
        cWarning() << "Cannot reconcile system locale without a selected timezone.";
        return false;
    }

    if ( m_geoIPPending && !m_geoIPResolved )
    {
        cDebug() << "Deferring locale persistence until the GeoIP fallback strategy completes.";
        return true;
    }

    const bool unchanged = !force && m_hasPersistedLocaleSettings
        && m_originalSystemTimezone == timezone
        && m_originalSystemLocale == localeMap;

    QStringList arguments;
    if ( unchanged )
    {
        // system.json is authoritative. Even if the UI selection matches it,
        // verify /etc/locale.conf, enabled locale.gen entries, generated locales,
        // and the active timezone on every Location-page initialization.
        arguments = {
            QStringLiteral( "locale" ),
            QStringLiteral( "reconcile" ),
            QStringLiteral( "--json" )
        };
    }
    else
    {
        // Changed selections are persisted to system.json first by the backend,
        // then generated and deployed into the actual system.
        arguments = {
            QStringLiteral( "locale" ),
            QStringLiteral( "apply" ),
            QStringLiteral( "--timezone" ),
            timezone,
            QStringLiteral( "--values-json" ),
            QString::fromUtf8( QJsonDocument( locale ).toJson( QJsonDocument::Compact ) ),
            QStringLiteral( "--json" )
        };
    }

    QProcess process;
    process.start( executable, arguments );
    if ( !process.waitForStarted( 5000 ) || !process.waitForFinished( 180000 )
        || process.exitStatus() != QProcess::NormalExit || process.exitCode() != 0 )
    {
        cWarning() << "Could not reconcile saved N0ctOS locale/timezone:"
                   << QString::fromLocal8Bit( process.readAllStandardError() );
        return false;
    }

    m_originalSystemTimezone = timezone;
    m_originalSystemLocale = localeMap;
    m_hasPersistedLocaleSettings = true;
    cDebug() << ( unchanged
        ? "Verified N0ctOS locale/timezone against system.json."
        : "Applied and persisted N0ctOS locale/timezone settings." );
    return true;
}

void
Config::setConfigurationMap( const QVariantMap& configurationMap )
{
    m_originalTimezone = Calamares::GeoIP::splitTZString( QTimeZone::systemTimeZoneId() );

    getLocaleGenLines( configurationMap, m_localeGenLines );
    getAdjustLiveTimezone( configurationMap, m_adjustLiveTimezone );
    getStartingTimezone( configurationMap, m_startingTimezone );
    m_hasPersistedLocaleSettings = loadSavedSystemLocaleSettings();
    m_geoIPPending = false;
    m_geoIPResolved = true;
    if ( !m_hasPersistedLocaleSettings )
    {
        getGeoIP( configurationMap, m_geoip );
        m_geoIPPending = m_geoip && m_geoip->isValid();
        m_geoIPResolved = !m_geoIPPending;
    }

#ifndef BUILD_AS_TEST
    if ( m_geoip && m_geoip->isValid() )
    {
        connect(
            Calamares::ModuleManager::instance(), &Calamares::ModuleManager::modulesLoaded, this, &Config::startGeoIP );
    }
#endif

    // Initialize from the authoritative N0ctOS system.json and immediately
    // verify the deployed locale files/generated locales against it. If no
    // saved state exists, persist and deploy the configured fallback instead.
    if ( Calamares::Settings::instance() && !Calamares::Settings::instance()->doChroot()
        && !m_geoIPPending )
    {
        setCurrentLocation();
        if ( !applyCurrentSettingsToSystem() )
        {
            cWarning() << "Initial N0ctOS locale reconciliation failed; system.json remains the desired state.";
        }
    }
}

Calamares::JobList
Config::createJobs()
{
    Calamares::JobList list;
    const auto* location = currentLocation();

    if ( location )
    {
        Calamares::Job* j = new SetTimezoneJob( location->region(), location->zone() );
        list.append( Calamares::job_ptr( j ) );
    }

    return list;
}

void
Config::finalizeGlobalStorage() const
{
    auto* gs = Calamares::JobQueue::instance()->globalStorage();
    updateGSLocale( gs, localeConfiguration() );
    updateGSLocation( gs, currentLocation() );
}

void
Config::startGeoIP()
{
    if ( !m_geoip || !m_geoip->isValid() )
    {
        m_geoIPPending = false;
        m_geoIPResolved = true;
        return;
    }

    Calamares::Network::Manager network;
    if ( network.hasInternet() || network.synchronousPing( m_geoip->url() ) )
    {
        using Watcher = QFutureWatcher< Calamares::GeoIP::RegionZonePair >;
        m_geoipWatcher = std::make_unique< Watcher >();
        m_geoipWatcher->setFuture( m_geoip->query() );
        connect( m_geoipWatcher.get(), &Watcher::finished, this, &Config::completeGeoIP );
        return;
    }

    // Network lookup is unavailable: keep the internal default and make it
    // persistent now rather than writing it before GeoIP has had a chance.
    m_geoIPPending = false;
    m_geoIPResolved = true;
    cWarning() << "GeoIP is unavailable; using the internal timezone default."
               << m_startingTimezone.asString();
    setCurrentLocation();
    if ( Calamares::Settings::instance() && !Calamares::Settings::instance()->doChroot() )
    {
        applyCurrentSettingsToSystem( true );
    }
}

void
Config::completeGeoIP()
{
    Calamares::GeoIP::RegionZonePair result;
    if ( m_geoipWatcher )
    {
        result = m_geoipWatcher->result();
    }

    m_geoIPPending = false;
    m_geoIPResolved = true;

    if ( result.isValid() && !m_userSelectedLocation && !m_hasPersistedLocaleSettings )
    {
        cDebug() << "GeoIP selected timezone" << result.asString();
        m_startingTimezone = result;
        setCurrentLocation( result );
    }
    else if ( !result.isValid() )
    {
        cWarning() << "GeoIP did not return a valid timezone; retaining internal default."
                   << m_startingTimezone.asString();
        if ( !currentLocation() )
        {
            setCurrentLocation();
        }
    }
    else
    {
        cDebug() << "GeoIP result ignored because persisted or manually selected settings have priority.";
    }

    if ( Calamares::Settings::instance() && !Calamares::Settings::instance()->doChroot() )
    {
        applyCurrentSettingsToSystem( true );
    }

    m_geoipWatcher.reset();
    m_geoip.reset();
}

void
Config::cancel()
{
    if ( m_adjustLiveTimezone && ::geteuid() == 0 && m_originalTimezone.isValid() )
    {
        QProcess::execute( "timedatectl", { "set-timezone", m_originalTimezone.asString() } );
    }
}
