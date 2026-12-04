/* === This file is part of Calamares - <https://calamares.io> ===
 *
 *   SPDX-FileCopyrightText: 2014 Teo Mrnjavac <teo@kde.org>
 *   SPDX-FileCopyrightText: 2017-2020 Adriaan de Groot <groot@kde.org>
 *   SPDX-License-Identifier: GPL-3.0-or-later
 *
 *   Calamares is Free Software: see the License-Identifier above.
 *
 */

#include "CalamaresApplication.h"

#include "CalamaresConfig.h"
#include "Settings.h"
#include "utils/Dirs.h"
#include "utils/Logger.h"
#include "utils/Retranslator.h"

// From 3rdparty/
#include "kdsingleapplication.h"

#include <KAboutData>
#ifdef BUILD_CRASH_REPORTING
#include <KCrash>
#endif

#include <QCommandLineParser>
#include <QDebug>
#include <QDir>
#include <QFile>
#include <QFileInfo>
#include <QJsonDocument>
#include <QJsonObject>
#include <QJsonParseError>
#include <QMessageBox>
#include <QProcess>
#include <QStandardPaths>
#include <QPushButton>

#include <memory>
#include <unistd.h>

/** @brief Gets debug-level from -D command-line-option
 *
 * If unset, use LOGERROR (corresponding to -D1), although
 * effectively -D2 is the lowest level you can set for
 * logging-to-the-console, and everything always gets
 * logged to the session file).
 */
static unsigned int
debug_level( QCommandLineParser& parser, QCommandLineOption& levelOption )
{
    if ( !parser.isSet( levelOption ) )
    {
        return Logger::LOGERROR;
    }

    bool ok = true;
    int l = parser.value( levelOption ).toInt( &ok );
    if ( !ok || ( l < 0 ) )
    {
        return Logger::LOGVERBOSE;
    }
    else
    {
        return static_cast< unsigned int >( l );  // l >= 0
    }
}

/** @brief Handles the command-line arguments
 *
 * Sets up internals for Calamares based on command-line arguments like `-D`,
 * `-d`, etc. Returns @c true if this is a *debug* run, i.e. if the `-d`
 * command-line flag is given, @c false otherwise.
 */
static bool
handle_args( CalamaresApplication& a )
{
    QCommandLineOption debugOption( QStringList { "d", "debug" },
                                    "Also look in current directory for configuration. Implies -D8." );
    QCommandLineOption debugLevelOption(
        QStringLiteral( "D" ), "Verbose output for debugging purposes (0-8).", "level" );
    QCommandLineOption debugTxOption( QStringList { "T", "debug-translation" },
                                      "Also look in the current directory for translation." );

    QCommandLineOption configOption(
        QStringList { "c", "config" }, "Configuration directory to use, for testing purposes.", "config" );
    QCommandLineOption xdgOption( QStringList { "X", "xdg-config" }, "Use XDG_{CONFIG,DATA}_DIRS as well." );

    QCommandLineParser parser;
    parser.setApplicationDescription( "N0ctOS installer and system configurator" );
    parser.addHelpOption();
    parser.addVersionOption();

    parser.addOption( debugOption );
    parser.addOption( debugLevelOption );
    parser.addOption( configOption );
    parser.addOption( xdgOption );
    parser.addOption( debugTxOption );

    parser.process( a );

    Logger::setupLogLevel( parser.isSet( debugOption ) ? Logger::LOGVERBOSE : debug_level( parser, debugLevelOption ) );
    if ( parser.isSet( configOption ) )
    {
        Calamares::setAppDataDir( QDir( parser.value( configOption ) ) );
    }
    if ( parser.isSet( xdgOption ) )
    {
        Calamares::setXdgDirs();
    }
    Calamares::setAllowLocalTranslation( parser.isSet( debugOption ) || parser.isSet( debugTxOption ) );

    return parser.isSet( debugOption );
}

namespace
{
enum class N0ctOSMode
{
    Install,
    Modify,
    Cancel
};

QString
readOsReleaseId( const QString& path )
{
    QFile file( path );
    if ( !file.open( QIODevice::ReadOnly | QIODevice::Text ) )
    {
        return {};
    }

    while ( !file.atEnd() )
    {
        const QByteArray line = file.readLine().trimmed();
        const qsizetype separator = line.indexOf( '=' );
        if ( separator < 0 || line.left( separator ).trimmed() != "ID" )
        {
            continue;
        }

        QByteArray value = line.mid( separator + 1 ).trimmed();
        if ( value.size() >= 2
             && ( ( value.startsWith( '"' ) && value.endsWith( '"' ) )
                  || ( value.startsWith( '\'' ) && value.endsWith( '\'' ) ) ) )
        {
            value = value.mid( 1, value.size() - 2 );
        }
        else
        {
            const qsizetype comment = value.indexOf( '#' );
            if ( comment >= 0 )
            {
                value = value.left( comment ).trimmed();
            }
        }

        return QString::fromUtf8( value ).trimmed().toLower();
    }

    return {};
}

QString
osReleaseId()
{
    // N0ctOS keeps its product identity separately from Arch's base
    // /etc/os-release. Prefer the product file so an Arch-derived system
    // is identified as N0ctOS instead of falling through to generic settings.
    const QStringList candidates{
        QStringLiteral( "/usr/share/N0ctOS/os-release" ),
        QStringLiteral( "/etc/os-release" ),
        QStringLiteral( "/usr/lib/os-release" ),
    };

    for ( const QString& path : candidates )
    {
        const QString id = readOsReleaseId( path );
        if ( !id.isEmpty() )
        {
            qInfo().noquote() << "N0ctOS Setup detected OS ID" << id << "from" << path;
            return id;
        }
    }

    qWarning() << "N0ctOS Setup could not find an ID in the known os-release files.";
    return {};
}

QString
n0ctosSettingsPath( const QString& mode )
{
    return QString::fromUtf8( CMAKE_INSTALL_FULL_SYSCONFDIR )
        + QStringLiteral( "/n0ct-setup/n0ctos/%1/settings.conf" ).arg( mode );
}

bool
n0ctosCallerCanManageOthers()
{
    // A non-root N0ct Setup UI process is the ordinary desktop-user path.
    if ( geteuid() != 0 )
    {
        return false;
    }

    // Query the same account authorization backend used by the UI and jobs.
    // This preserves PKEXEC_UID/SUDO_UID semantics and fails closed if the
    // helper is missing or cannot establish the original caller's rights.
    const QString executable = QStandardPaths::findExecutable( QStringLiteral( "n0ct-setup" ) );
    if ( executable.isEmpty() )
    {
        return false;
    }

    QProcess process;
    process.setProgram( executable );
    process.setArguments( { QStringLiteral( "accounts" ), QStringLiteral( "--json" ) } );
    process.start();

    if ( !process.waitForStarted( 3000 ) || !process.waitForFinished( 5000 ) )
    {
        process.kill();
        process.waitForFinished();
        return false;
    }

    if ( process.exitStatus() != QProcess::NormalExit || process.exitCode() != 0 )
    {
        return false;
    }

    QJsonParseError parseError;
    const QJsonDocument document = QJsonDocument::fromJson(
        process.readAllStandardOutput(), &parseError );
    return parseError.error == QJsonParseError::NoError
        && document.isObject()
        && document.object().value( QStringLiteral( "can_manage_others" ) ).toBool( false );
}

N0ctOSMode
selectN0ctOSMode()
{
    QMessageBox selector;
    selector.setIcon( QMessageBox::Question );
    selector.setWindowTitle( QObject::tr( "N0ctOS Setup" ) );
    selector.setText( QObject::tr( "What would you like to do?" ) );
    selector.setInformativeText(
        QObject::tr( "Install N0ctOS on another drive, or modify this running N0ctOS installation?" ) );

    QPushButton* installButton = selector.addButton(
        QObject::tr( "Install N0ctOS" ), QMessageBox::AcceptRole );
    QPushButton* modifyButton = selector.addButton(
        QObject::tr( "Modify this system" ), QMessageBox::ActionRole );
    selector.addButton( QMessageBox::Cancel );
    selector.setDefaultButton( installButton );
    selector.exec();

    if ( selector.clickedButton() == installButton )
    {
        return N0ctOSMode::Install;
    }
    if ( selector.clickedButton() == modifyButton )
    {
        return N0ctOSMode::Modify;
    }
    return N0ctOSMode::Cancel;
}

QString
selectN0ctOSSettings( bool& cancelled )
{
    cancelled = false;

    // A user-supplied -c/--config must retain full control over settings.
    if ( Calamares::isAppDataDirOverridden() )
    {
        return {};
    }

    const QString id = osReleaseId();
    if ( id == QStringLiteral( "n0ctos-iso" ) )
    {
        qInfo() << "Detected the N0ctOS live image; selecting the fresh-install profile.";
        return n0ctosSettingsPath( QStringLiteral( "install" ) );
    }

    if ( id == QStringLiteral( "n0ctos" ) )
    {
        // Ordinary users may configure their own XDG preferences without
        // authenticating as root. Only callers authorized by n0ct-setup get
        // the system-level Install/Modify selector.
        if ( !n0ctosCallerCanManageOthers() )
        {
            qInfo() << "Detected installed N0ctOS for an unprivileged caller; selecting user Modify profile.";
            return n0ctosSettingsPath( QStringLiteral( "modify-user" ) );
        }

        const N0ctOSMode mode = selectN0ctOSMode();
        if ( mode == N0ctOSMode::Cancel )
        {
            cancelled = true;
            return {};
        }

        const QString profile = mode == N0ctOSMode::Install
            ? QStringLiteral( "install" )
            : QStringLiteral( "modify" );
        qInfo().noquote() << "Detected installed N0ctOS; selected profile:" << profile;
        return n0ctosSettingsPath( profile );
    }

    // Arch and other live systems follow the ordinary fresh-install profile.
    qInfo() << "No N0ctOS product ID found; using the generic fresh-install profile.";
    return {};
}
}  // namespace

int
main( int argc, char* argv[] )
{
#if QT_VERSION < QT_VERSION_CHECK( 6, 0, 0 )
    // Not needed in Qt6
    QApplication::setAttribute( Qt::AA_EnableHighDpiScaling );
#endif
    CalamaresApplication a( argc, argv );

    KAboutData aboutData( "n0ct-setup-ui",
                          "N0ctOS Setup",
                          a.applicationVersion(),
                          "N0ctOS installer and system configurator",
                          KAboutLicense::GPL_V3,
                          QString(),
                          QString(),
                          "https://n0ctaneteam.github.io",
                          "https://github.com/n0ctaneteam/n0ct-setup/issues" );
    KAboutData::setApplicationData( aboutData );
    a.setApplicationDisplayName( QString() );  // To keep the application log path under the N0ctOS Setup name

#ifdef BUILD_CRASH_REPORTING
    KCrash::initialize();
    // KCrash::setCrashHandler();
    KCrash::setDrKonqiEnabled( true );
    KCrash::setFlags( KCrash::SaferDialog | KCrash::AlwaysDirectly );
#endif

    std::unique_ptr< KDSingleApplication > possiblyUnique;
    const bool is_debug = handle_args( a );
    if ( !is_debug )
    {
        possiblyUnique = std::make_unique< KDSingleApplication >();
        if ( !possiblyUnique->isPrimaryInstance() )
        {
            qCritical() << "N0ctOS Setup is already running.";
            return 87;  // EUSERS on Linux
        }
    }

    bool modeSelectionCancelled = false;
    const QString n0ctosSettings = selectN0ctOSSettings( modeSelectionCancelled );
    if ( modeSelectionCancelled )
    {
        return 0;
    }

    if ( !n0ctosSettings.isEmpty() )
    {
        qInfo().noquote() << "Loading N0ctOS settings profile:" << n0ctosSettings;
        const QFileInfo profileFile( n0ctosSettings );
        if ( !profileFile.isFile() || !profileFile.isReadable() )
        {
            qCritical() << "N0ctOS settings profile is missing or unreadable:" << n0ctosSettings;
            return 78;
        }
        Calamares::Settings::init( profileFile.absoluteFilePath(), is_debug );
    }
    else
    {
        Calamares::Settings::init( is_debug );
    }

    if ( !Calamares::Settings::instance() || !Calamares::Settings::instance()->isValid() )
    {
        qCritical() << "N0ctOS Setup has invalid settings, shutting down.";
        return 78;  // EX_CONFIG on FreeBSD
    }
    a.init();
    return a.exec();
}
