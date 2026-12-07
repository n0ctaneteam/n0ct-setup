/* === This file is part of Calamares - <https://calamares.io> ===
 *
 *   SPDX-FileCopyrightText: 2014-2015 Teo Mrnjavac <teo@kde.org>
 *   SPDX-FileCopyrightText: 2017 2019, Adriaan de Groot <groot@kde.org>
 *   SPDX-FileCopyrightText: 2019 Collabora Ltd <arnaud.ferraris@collabora.com>
 *   SPDX-License-Identifier: GPL-3.0-or-later
 *
 *   Calamares is Free Software: see the License-Identifier above.
 *
 */

#include "FinishedViewStep.h"

#include "Config.h"
#include "FinishedPage.h"

#include "JobQueue.h"
#include "ViewManager.h"
#include "viewpages/ExecutionViewStep.h"

#include <QApplication>

FinishedViewStep::FinishedViewStep( QObject* parent )
    : Calamares::ViewStep( parent )
    , m_config( new Config( this ) )
    , m_widget( new FinishedPage( m_config ) )
{
    auto jq = Calamares::JobQueue::instance();
    connect( jq, &Calamares::JobQueue::failed, m_config, &Config::onInstallationFailed );
    connect( jq, &Calamares::JobQueue::failed, m_widget, &FinishedPage::onInstallationFailed );

    emit nextStatusChanged( true );
}


FinishedViewStep::~FinishedViewStep()
{
    if ( m_widget && m_widget->parent() == nullptr )
    {
        m_widget->deleteLater();
    }
}


QString
FinishedViewStep::prettyName() const
{
    return tr( "Finish", "@label" );
}


QWidget*
FinishedViewStep::widget()
{
    return m_widget;
}


bool
FinishedViewStep::isNextEnabled() const
{
    return false;
}


bool
FinishedViewStep::isBackEnabled() const
{
    return true;
}


void
FinishedViewStep::back()
{
    auto* manager = Calamares::ViewManager::instance();
    if ( !manager )
    {
        return;
    }

    const auto steps = manager->viewSteps();
    const int current = manager->currentStepIndex();
    for ( int index = current - 1; index >= 0; --index )
    {
        if ( qobject_cast< Calamares::ExecutionViewStep* >( steps.at( index ) ) )
        {
            // Return to Summary, the final configuration page before execution.
            manager->enablePostExecutionNavigation();
            if ( index > 0 )
            {
                manager->navigateToStep( index - 1 );
            }
            return;
        }
    }
}


bool
FinishedViewStep::isAtBeginning() const
{
    // A custom back() handler returns to the configuration phase. Treating
    // Finish as a beginning would make ViewManager::back() enter execution.
    return false;
}


bool
FinishedViewStep::isAtEnd() const
{
    return true;
}


void
FinishedViewStep::onActivate()
{
    if ( m_activated )
    {
        return;
    }
    m_activated = true;
    m_config->doNotify();
    connect( qApp, &QApplication::aboutToQuit, m_config, qOverload<>( &Config::doRestart ) );
}


Calamares::JobList
FinishedViewStep::jobs() const
{
    return Calamares::JobList();
}

void
FinishedViewStep::setConfigurationMap( const QVariantMap& configurationMap )
{
    m_config->setConfigurationMap( configurationMap );
}

CALAMARES_PLUGIN_FACTORY_DEFINITION( FinishedViewStepFactory, registerPlugin< FinishedViewStep >(); )
