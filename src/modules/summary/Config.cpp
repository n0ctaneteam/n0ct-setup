/* === This file is part of Calamares - <https://calamares.io> ===
 *
 *   SPDX-FileCopyrightText: 2020, Camilo Higuita <milo.h@aol.com>
 *   SPDX-FileCopyrightText: 2021 Anke Boersma <demm@kaosx.us>
 *   SPDX-License-Identifier: GPL-3.0-or-later
 *
 *   Calamares is Free Software: see the License-Identifier above.
 *
 */

#include "Config.h"

#include "SummaryModel.h"

#include "Branding.h"
#include "Settings.h"
#include "ViewManager.h"
#include "utils/Gui.h"
#include "utils/Logger.h"
#include "utils/Retranslator.h"
#include "viewpages/ExecutionViewStep.h"

#include <QMetaObject>

Config::Config( QObject* parent )
    : QObject( parent )
    , m_summary( new SummaryModel( this ) )

{
    CALAMARES_RETRANSLATE_SLOT( &Config::retranslate );
    retranslate();
}

void
Config::retranslate()
{
    m_title = tr( "Summary", "@label" );

    if ( Calamares::Settings::instance()->isSetupMode() )
    {
        m_message = tr( "This is an overview of what will happen once you start "
                        "the setup procedure." );
    }
    else
    {
        m_message = tr( "This is an overview of what will happen once you start "
                        "the install procedure." );
    }
    Q_EMIT titleChanged( m_title );
    Q_EMIT messageChanged( m_message );
}

Calamares::ViewStepList
Config::stepsForSummary( const Calamares::ViewStep* upToHere )
{
    Calamares::ViewStepList steps;
    for ( Calamares::ViewStep* step : Calamares::ViewManager::instance()->viewSteps() )
    {
        // *Assume* that if there's an exec step in the sequence,
        // we don't need a summary for steps before it. This works in
        // practice if there's a summary step before each exec --
        // and in practice, there's only one of each.
        if ( qobject_cast< Calamares::ExecutionViewStep* >( step ) )
        {
            steps.clear();
            continue;
        }

        // Having reached the parent view-step of the Config object,
        // we know we're providing a summary of steps up until this
        // view step, so we now have steps since the previous exec, up
        // to this summary.
        if ( upToHere == step )
        {
            break;
        }

        steps.append( step );
    }
    return steps;
}


void
Config::collectSummaries( const Calamares::ViewStep* upToHere, Widgets withWidgets )
{
    m_summary->setSummaryList( stepsForSummary( upToHere ), withWidgets == Widgets::Enabled );
}

void
Config::clearSummaries()
{
    m_summary->setSummaryList( {}, false );
}

void
Config::setApplyStatus( const QString& message )
{
    if ( m_applyStatus != message )
    {
        m_applyStatus = message;
        Q_EMIT applyStatusChanged( m_applyStatus );
    }
}

void
Config::applyPendingChanges()
{
    if ( m_applying )
    {
        return;
    }

    m_pendingApplyTargets.clear();
    m_pendingApplyIndex = 0;
    for ( Calamares::ViewStep* step : Calamares::ViewManager::instance()->viewSteps() )
    {
        if ( step && step->metaObject()->indexOfMethod( "applyPendingChanges()" ) >= 0 )
        {
            m_pendingApplyTargets.append( step );
        }
    }

    if ( m_pendingApplyTargets.isEmpty() )
    {
        setApplyStatus( tr( "No bulk-apply actions are available. Remaining setup selections will be processed when you continue." ) );
        return;
    }

    m_applying = true;
    Q_EMIT applyingChanged( true );
    setApplyStatus( tr( "Applying pending changes…" ) );
    runNextPendingApply();
}

void
Config::runNextPendingApply()
{
    if ( m_pendingApplyIndex >= m_pendingApplyTargets.size() )
    {
        m_currentApplyTarget.clear();
        m_applying = false;
        Q_EMIT applyingChanged( false );
        if ( auto* viewManager = Calamares::ViewManager::instance() )
        {
            if ( auto* currentStep = viewManager->currentStep() )
            {
                collectSummaries( currentStep, Widgets::Disabled );
            }
        }
        setApplyStatus( tr( "All available pending changes have been applied or queued for Setup." ) );
        return;
    }

    QObject* target = m_pendingApplyTargets.at( m_pendingApplyIndex );
    if ( !target )
    {
        ++m_pendingApplyIndex;
        runNextPendingApply();
        return;
    }

    m_currentApplyTarget = target;
    if ( m_pendingApplyConnection )
    {
        QObject::disconnect( m_pendingApplyConnection );
    }
    m_pendingApplyConnection = QObject::connect(
        target,
        SIGNAL( pendingApplyFinished( bool, QString ) ),
        this,
        SLOT( onPendingTargetApplyFinished( bool, QString ) ) );

    auto* viewStep = qobject_cast< Calamares::ViewStep* >( target );
    setApplyStatus( tr( "Applying %1…" )
                        .arg( viewStep ? viewStep->prettyName() : tr( "setup changes" ) ) );

    const bool invoked = QMetaObject::invokeMethod(
        target, "applyPendingChanges", Qt::DirectConnection );
    if ( !invoked )
    {
        setApplyStatus( tr( "A setup page did not expose its bulk-apply action. Continuing with the remaining pages." ) );
        ++m_pendingApplyIndex;
        runNextPendingApply();
    }
}

void
Config::onPendingTargetApplyFinished( bool success, const QString& message )
{
    if ( m_pendingApplyConnection )
    {
        QObject::disconnect( m_pendingApplyConnection );
    }
    m_currentApplyTarget.clear();

    if ( !success )
    {
        m_applying = false;
        Q_EMIT applyingChanged( false );
        if ( auto* viewManager = Calamares::ViewManager::instance() )
        {
            if ( auto* currentStep = viewManager->currentStep() )
            {
                collectSummaries( currentStep, Widgets::Disabled );
            }
        }
        setApplyStatus( message.isEmpty()
                            ? tr( "A pending change could not be applied. Review the affected page." )
                            : message );
        return;
    }

    if ( !message.isEmpty() )
    {
        setApplyStatus( message );
    }
    ++m_pendingApplyIndex;
    runNextPendingApply();
}
