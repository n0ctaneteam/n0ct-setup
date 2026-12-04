/* === This file is part of Calamares - <https://calamares.io> ===
 *
 *   SPDX-FileCopyrightText: 2014-2015 Teo Mrnjavac <teo@kde.org>
 *   SPDX-FileCopyrightText: 2018 Adriaan de Groot <groot@kde.org>
 *   SPDX-License-Identifier: GPL-3.0-or-later
 *
 *   Calamares is Free Software: see the License-Identifier above.
 *
 */
#include "CalamaresApplication.h"

#include "CalamaresConfig.h"
#include "CalamaresVersionX.h"
#include "CalamaresWindow.h"
#include "progresstree/ProgressTreeView.h"

#include "Branding.h"
#include "JobQueue.h"
#include "Settings.h"
#include "ViewManager.h"
#include "locale/TranslationsModel.h"
#include "modulesystem/ModuleManager.h"
#include "utils/Dirs.h"
#include "utils/Gui.h"
#include "utils/Logger.h"
#include "utils/System.h"
#ifdef WITH_QML
#include "utils/Qml.h"
#endif
#include "utils/Retranslator.h"
#include "viewpages/ViewStep.h"

#include <QColor>
#include <QDir>
#include <QFileInfo>
#include <QScreen>
#include <QPalette>
#include <QStyleFactory>
#ifdef WITH_QML
#include <QQuickStyle>
#endif
#include <QTimer>

/// @brief Convenience for "are the settings in debug mode"
static bool
isDebug()
{
    return Calamares::Settings::instance() && Calamares::Settings::instance()->debugMode();
}

CalamaresApplication::CalamaresApplication( int& argc, char* argv[] )
    : QApplication( argc, argv )
    , m_mainwindow( nullptr )
    , m_moduleManager( nullptr )
{
    // Do not inherit a desktop-specific style. Force Fusion with a shared dark
    // palette so both QWidget and Qt Quick Controls use the N0ctOS dark shell.
    if ( QStyle* fusionStyle = QStyleFactory::create( QStringLiteral( "Fusion" ) ) )
    {
        QApplication::setStyle( fusionStyle );
    }
    else
    {
        qCritical() << "Could not create the required Qt Fusion widget style.";
    }

    QPalette darkPalette;
    darkPalette.setColor( QPalette::Window, QColor( "#0f0529" ) );
    darkPalette.setColor( QPalette::WindowText, QColor( "#f0edff" ) );
    darkPalette.setColor( QPalette::Base, QColor( "#100726" ) );
    darkPalette.setColor( QPalette::AlternateBase, QColor( "#1a0b38" ) );
    darkPalette.setColor( QPalette::ToolTipBase, QColor( "#1a0b38" ) );
    darkPalette.setColor( QPalette::ToolTipText, QColor( "#f0edff" ) );
    darkPalette.setColor( QPalette::Text, QColor( "#f0edff" ) );
    darkPalette.setColor( QPalette::Button, QColor( "#21103d" ) );
    darkPalette.setColor( QPalette::ButtonText, QColor( "#f0edff" ) );
    darkPalette.setColor( QPalette::BrightText, QColor( "#ff3fa9" ) );
    darkPalette.setColor( QPalette::Highlight, QColor( "#bf0c7d" ) );
    darkPalette.setColor( QPalette::HighlightedText, QColor( "#ffffff" ) );
    darkPalette.setColor( QPalette::Link, QColor( "#00d6e6" ) );
    darkPalette.setColor( QPalette::LinkVisited, QColor( "#df1c8d" ) );
    darkPalette.setColor( QPalette::Light, QColor( "#39245a" ) );
    darkPalette.setColor( QPalette::Midlight, QColor( "#24133f" ) );
    darkPalette.setColor( QPalette::Mid, QColor( "#120a24" ) );
    darkPalette.setColor( QPalette::Dark, QColor( "#090316" ) );
    darkPalette.setColor( QPalette::Shadow, QColor( "#05010d" ) );
    darkPalette.setColor( QPalette::Disabled, QPalette::Text, QColor( "#807895" ) );
    darkPalette.setColor( QPalette::Disabled, QPalette::ButtonText, QColor( "#807895" ) );
    QApplication::setPalette( darkPalette );

#ifdef WITH_QML
    // QApplication::setStyle() does not affect QML controls. Set both the
    // Fusion style and its dark color scheme before creating any QML engine.
    QQuickStyle::setStyle( QStringLiteral( "Fusion" ) );
#if QT_VERSION >= QT_VERSION_CHECK( 6, 5, 0 )
    QQuickStyle::setColorScheme( Qt::ColorScheme::Dark );
#else
    QQuickStyle::setTheme( QQuickStyle::Dark );
#endif
#endif

    // Setting the organization name makes the default cache
    // directory -- where Calamares stores logs, for instance --
    // <org>/<app>/, so we end up with ~/.cache/Calamares/calamares/
    // which is excessively squidly.
    //
    // setOrganizationName( QStringLiteral( CALAMARES_ORGANIZATION_NAME ) );
    setOrganizationDomain( QStringLiteral( CALAMARES_ORGANIZATION_DOMAIN ) );
    setApplicationName( QStringLiteral( CALAMARES_APPLICATION_NAME ) );
    setApplicationVersion( QStringLiteral( CALAMARES_VERSION ) );

    QFont f = font();
    Calamares::setDefaultFontSize( f.pointSize() );
}

void
CalamaresApplication::init()
{
    Logger::setupLogfile();
    cDebug() << "N0ctOS Setup version:" << CALAMARES_VERSION;
    cDebug() << Logger::SubEntry << "Using Qt version:" << qVersion();
    cDebug() << Logger::SubEntry << "Using Qt widget style:" << style()->metaObject()->className();
#ifdef WITH_QML
    cDebug() << Logger::SubEntry << "Using Qt Quick Controls style:" << QQuickStyle::name();
#endif
    cDebug() << Logger::SubEntry << "Build type:" << CMAKE_BUILD_TYPE;
#ifdef WITH_PYBIND11
    cDebug() << Logger::SubEntry << "Using PyBind11";
#endif
#ifdef WITH_BOOST_PYTHON
    cDebug() << Logger::SubEntry << "Using Boost Python";
#endif
    cDebug() << Logger::SubEntry << "Using settings:" << Calamares::Settings::instance()->path();
    cDebug() << Logger::SubEntry << "Using log file:" << Logger::logFile();
    cDebug() << Logger::SubEntry << "Languages:" << Calamares::Locale::availableLanguages();

    if ( !Calamares::Settings::instance() )
    {
        cError() << "Must create N0ctOS Setup settings before the application.";
        ::exit( 1 );
    }
    initQmlPath();
    initBranding();

    Calamares::installTranslator();

    setQuitOnLastWindowClosed( false );
    setWindowIcon( QIcon( Calamares::Branding::instance()->imagePath( Calamares::Branding::ProductIcon ) ) );

    cDebug() << Logger::SubEntry << "STARTUP: initSettings, initQmlPath, initBranding done";

    initModuleManager();  //also shows main window

    cDebug() << Logger::SubEntry << "STARTUP: initModuleManager: module init started";
}

CalamaresApplication::~CalamaresApplication()
{
    Logger::CDebug( Logger::LOGVERBOSE ) << "Shutting down N0ctOS Setup...";
    Logger::CDebug( Logger::LOGVERBOSE ) << Logger::SubEntry << "Finished shutdown.";
}

CalamaresApplication*
CalamaresApplication::instance()
{
    return qobject_cast< CalamaresApplication* >( QApplication::instance() );
}

CalamaresWindow*
CalamaresApplication::mainWindow()
{
    return m_mainwindow;
}

static QStringList
brandingFileCandidates( bool assumeBuilddir, const QString& brandingFilename )
{
    QStringList brandingPaths;
    if ( Calamares::isAppDataDirOverridden() )
    {
        brandingPaths << Calamares::appDataDir().absoluteFilePath( brandingFilename );
    }
    else
    {
        if ( assumeBuilddir )
        {
            brandingPaths << ( QDir::currentPath() + QStringLiteral( "/src/" ) + brandingFilename );
        }
        if ( Calamares::haveExtraDirs() )
        {
            for ( auto s : Calamares::extraDataDirs() )
            {
                brandingPaths << ( s + brandingFilename );
            }
        }
        brandingPaths << QDir( CMAKE_INSTALL_FULL_SYSCONFDIR "/n0ct-setup/" ).absoluteFilePath( brandingFilename );
        brandingPaths << Calamares::appDataDir().absoluteFilePath( brandingFilename );
    }

    return brandingPaths;
}

void
CalamaresApplication::initQmlPath()
{
#ifdef WITH_QML
    if ( !Calamares::initQmlModulesDir() )
    {
        ::exit( EXIT_FAILURE );
    }
#endif
}

void
CalamaresApplication::initBranding()
{
    QString brandingComponentName = Calamares::Settings::instance()->brandingComponentName();
    if ( brandingComponentName.simplified().isEmpty() )
    {
        cError() << "FATAL: branding component not set in settings.conf";
        ::exit( EXIT_FAILURE );
    }

    QString brandingDescriptorSubpath = QString( "branding/%1/branding.desc" ).arg( brandingComponentName );
    QStringList brandingFileCandidatesByPriority = brandingFileCandidates( isDebug(), brandingDescriptorSubpath );

    QFileInfo brandingFile;
    bool found = false;

    foreach ( const QString& path, brandingFileCandidatesByPriority )
    {
        QFileInfo pathFi( path );
        if ( pathFi.exists() && pathFi.isReadable() )
        {
            brandingFile = pathFi;
            found = true;
            break;
        }
    }

    if ( !found || !brandingFile.exists() || !brandingFile.isReadable() )
    {
        cError() << "Cowardly refusing to continue startup without branding."
                 << Logger::DebugList( brandingFileCandidatesByPriority );
        if ( Calamares::isAppDataDirOverridden() )
        {
            cError() << "FATAL: explicitly configured application data directory is missing" << brandingComponentName;
        }
        else
        {
            cError() << "FATAL: none of the expected branding descriptor file paths exist.";
        }
        ::exit( EXIT_FAILURE );
    }

    new Calamares::Branding( brandingFile.absoluteFilePath(), this, devicePixelRatio() );
}

void
CalamaresApplication::initModuleManager()
{
    m_moduleManager = new Calamares::ModuleManager( Calamares::Settings::instance()->modulesSearchPaths(), this );
    connect( m_moduleManager, &Calamares::ModuleManager::initDone, this, &CalamaresApplication::initView );
    m_moduleManager->init();
}

/** @brief centers the widget @p w on (a) screen
 *
 * This tries to duplicate the (deprecated) qApp->desktop()->availableGeometry()
 * placement by iterating over screens and putting Calamares in the first
 * one where it fits; this is *generally* the primary screen.
 *
 * With debugging, it would look something like this (2 screens attached,
 * primary at +1080+240 because I have a very strange X setup). Before
 * being mapped, the Calamares window is at +0+0 but does have a size.
 * The first screen's geometry includes the offset from the origin in
 * screen coordinates.
 *
 *  Proposed window size: 1024 520
 *  Window QRect(0,0 1024x520)
 *  Screen QRect(1080,240 2560x1440)
 *  Moving QPoint(1848,700)
 *  Screen QRect(0,0 1080x1920)
 *
 */
static void
centerWindowOnScreen( QWidget* w )
{
    QList< QScreen* > screens = qApp->screens();
    QPoint windowCenter = w->rect().center();
    QSize windowSize = w->rect().size();

    for ( const auto* screen : screens )
    {
        QSize screenSize = screen->availableGeometry().size();
        if ( ( screenSize.width() >= windowSize.width() ) && ( screenSize.height() >= windowSize.height() ) )
        {
            w->move( screen->availableGeometry().center() - windowCenter );
            break;
        }
    }
}

void
CalamaresApplication::initView()
{
    cDebug() << "STARTUP: initModuleManager: all modules init done";
    initJobQueue();
    cDebug() << "STARTUP: initJobQueue done";

    m_mainwindow = new CalamaresWindow();  //also creates ViewManager

    connect( m_moduleManager, &Calamares::ModuleManager::modulesLoaded, this, &CalamaresApplication::initViewSteps );
    connect( m_moduleManager, &Calamares::ModuleManager::modulesFailed, this, &CalamaresApplication::initFailed );

    QTimer::singleShot( 0, m_moduleManager, &Calamares::ModuleManager::loadModules );

    if ( Calamares::Branding::instance() && Calamares::Branding::instance()->windowPlacementCentered() )
    {
        centerWindowOnScreen( m_mainwindow );
    }
    cDebug() << "STARTUP: N0ct Setup window created; loadModules started";
}

void
CalamaresApplication::initViewSteps()
{
    cDebug() << "STARTUP: loadModules for all modules done";
    m_moduleManager->checkRequirements();
    if ( Calamares::Branding::instance()->windowMaximize() )
    {
        m_mainwindow->setWindowFlag( Qt::FramelessWindowHint );
        m_mainwindow->showMaximized();
    }
    else
    {
        m_mainwindow->show();
    }

    cDebug() << "STARTUP: Window now visible and ProgressTreeView populated";
    cDebug() << Logger::SubEntry << Calamares::ViewManager::instance()->viewSteps().count() << "view steps loaded.";
    Calamares::ViewManager::instance()->onInitComplete();
}

void
CalamaresApplication::initFailed( const QStringList& l )
{
    cError() << "STARTUP: failed modules are" << l;
    m_mainwindow->show();
}

void
CalamaresApplication::initJobQueue()
{
    Calamares::JobQueue* jobQueue = new Calamares::JobQueue( this );
    new Calamares::System( Calamares::Settings::instance()->doChroot(), this );
    Calamares::Branding::instance()->setGlobals( jobQueue->globalStorage() );
}
