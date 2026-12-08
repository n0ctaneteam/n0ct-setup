#include <QGuiApplication>
#include <QQmlComponent>
#include <QQmlContext>
#include <QQmlEngine>
#include <QQuickItem>
#include <QVariant>
#include <QVariantList>
#include <QVariantMap>
#include <QDebug>

#include <array>

int
main( int argc, char** argv )
{
    QGuiApplication application( argc, argv );
    QQmlEngine engine;
    QObject config;

    const QVariantList emptyList;
    const QVariantMap emptyMap;
    const auto set = [ &config ]( const char* name, const QVariant& value )
    {
        config.setProperty( name, value );
    };

    set( "pageTitle", QStringLiteral( "Settings smoke test" ) );
    set( "pageSubtitle", QStringLiteral( "Headless QML component validation" ) );
    set( "pageIcon", QStringLiteral( "◈" ) );
    set( "pageId", QStringLiteral( "advanced" ) );
    set( "mode", QStringLiteral( "modify" ) );
    set( "statusMessage", QString() );
    set( "errorMessage", QString() );
    set( "defaultGreeter", QString() );
    set( "services", emptyList );
    set( "selectedService", QVariantMap{
        { QStringLiteral( "unit" ), QString() },
        { QStringLiteral( "properties" ), emptyMap }
    } );
    set( "serviceDetailLoading", false );
    set( "serviceActionRunning", false );
    set( "applying", false );
    set( "ready", true );
    set( "environmentPendingCount", 0 );
    set( "powerHasChanges", false );
    set( "sessionHasChanges", false );
    set( "zramEnabled", false );
    set( "zramHasChanges", false );
    set( "powerCapabilities", QVariantMap{ { QStringLiteral( "conflicts" ), emptyList } } );
    set( "powerSettings", emptyMap );
    set( "zramInventory", QVariantMap{ { QStringLiteral( "supported_algorithms" ), emptyList } } );
    set( "zramSettings", QVariantMap{ { QStringLiteral( "compression_algorithm" ), QStringLiteral( "auto" ) } } );

    for ( const char* property : {
              "domains", "environmentProfiles", "availableGreeters", "powerBatteries",
              "powerThresholdBatteries", "powerConservationBatteries", "kernels",
              "customKernels", "hardwareCards", "hardwareDevices", "hardwareRecommendations"
          } )
    {
        set( property, emptyList );
    }

    QQmlContext context( engine.rootContext() );
    context.setContextProperty( QStringLiteral( "config" ), &config );

    const std::array< QString, 8 > pageIds{
        QStringLiteral( "drivers" ),
        QStringLiteral( "updates" ),
        QStringLiteral( "environments" ),
        QStringLiteral( "power" ),
        QStringLiteral( "sessions" ),
        QStringLiteral( "swap" ),
        QStringLiteral( "advanced" ),
        QStringLiteral( "unknown" )
    };

    for ( const QString& pageId : pageIds )
    {
        config.setProperty( "pageId", pageId );

        QQmlComponent component( &engine, QUrl( QStringLiteral( "qrc:/n0ctossettings.qml" ) ) );
        QObject* object = component.create( &context );
        if ( !object )
        {
            qCritical().noquote() << "Failed to instantiate settings QML for page"
                                  << pageId << "\n" << component.errorString();
            return 1;
        }

        if ( !qobject_cast< QQuickItem* >( object ) )
        {
            qCritical() << "Settings QML root is not a QQuickItem for page"
                        << pageId << "root type:"
                        << object->metaObject()->className();
            delete object;
            return 1;
        }

        delete object;
    }

    qInfo() << "Settings QML root instantiated successfully for all page IDs.";
    return 0;
}
