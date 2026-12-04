/* === This file is part of Calamares - <https://calamares.io> ===
 *
 *   SPDX-FileCopyrightText: 2014-2015 Teo Mrnjavac <teo@kde.org>
 *   SPDX-FileCopyrightText: 2017-2018 Adriaan de Groot <groot@kde.org>
 *   SPDX-FileCopyrightText: 2017 Gabriel Craciunescu <crazy@frugalware.org>
 *   SPDX-License-Identifier: GPL-3.0-or-later
 *
 *   Calamares is Free Software: see the License-Identifier above.
 *
 */

#include "UsersViewStep.h"

#include "Config.h"
#include "UsersPage.h"

#include "GlobalStorage.h"
#include "JobQueue.h"
#include "utils/Logger.h"
#include "utils/NamedEnum.h"
#include "utils/Variant.h"

#include <QStringList>

CALAMARES_PLUGIN_FACTORY_DEFINITION( UsersViewStepFactory, registerPlugin< UsersViewStep >(); )

UsersViewStep::UsersViewStep( QObject* parent )
    : Calamares::ViewStep( parent )
    , m_widget( nullptr )
    , m_config( new Config( this ) )
{
    connect( m_config, &Config::readyChanged, this, &UsersViewStep::nextStatusChanged );

    emit nextStatusChanged( m_config->isReady() );
}


UsersViewStep::~UsersViewStep()
{
    if ( m_widget && m_widget->parent() == nullptr )
    {
        m_widget->deleteLater();
    }
}


QString
UsersViewStep::prettyName() const
{
    return tr( "Users" );
}

QString
UsersViewStep::prettyStatus() const
{
    QStringList details;

    const QString fullName = m_config->fullName().trimmed();
    const QString loginName = m_config->loginName().trimmed();
    if ( !loginName.isEmpty() )
    {
        details.append( tr( "Create account <strong>%1</strong> (%2).")
                            .arg( loginName.toHtmlEscaped(), fullName.toHtmlEscaped() ) );
    }

    const QString hostname = m_config->hostname().trimmed();
    if ( !hostname.isEmpty() )
    {
        details.append( tr( "Set system hostname to <strong>%1</strong>." )
                            .arg( hostname.toHtmlEscaped() ) );
    }

    const QStringList groups = m_config->groupsForThisUser();
    if ( !groups.isEmpty() )
    {
        details.append( tr( "Add the account to groups: %1." )
                            .arg( groups.join( QStringLiteral( ", " ) ).toHtmlEscaped() ) );
    }

    if ( m_config->doAutoLogin() )
    {
        details.append( tr( "Enable automatic login for this account." ) );
    }

    if ( !m_config->writeRootPassword() )
    {
        details.append( tr( "Keep root login disabled." ) );
    }
    else if ( m_config->reuseUserPasswordForRoot() )
    {
        details.append( tr( "Use the account password for the root account." ) );
    }
    else
    {
        details.append( tr( "Configure a separate root account password." ) );
    }

    if ( m_config->getActiveDirectoryUsed() )
    {
        details.append( tr( "Configure Active Directory integration." ) );
    }

    return details.join( QStringLiteral( "<br/>" ) );
}


QWidget*
UsersViewStep::widget()
{
    if ( !m_widget )
    {
        m_widget = new UsersPage( m_config );
    }
    return m_widget;
}


bool
UsersViewStep::isNextEnabled() const
{
    return m_config->isReady();
}


bool
UsersViewStep::isBackEnabled() const
{
    return true;
}


bool
UsersViewStep::isAtBeginning() const
{
    return true;
}


bool
UsersViewStep::isAtEnd() const
{
    return true;
}


Calamares::JobList
UsersViewStep::jobs() const
{
    return m_config->createJobs();
}


void
UsersViewStep::onActivate()
{
    if ( m_widget )
    {
        m_widget->onActivate();
    }
}


void
UsersViewStep::onLeave()
{
    m_config->finalizeGlobalStorage();
}


void
UsersViewStep::setConfigurationMap( const QVariantMap& configurationMap )
{
    m_config->setConfigurationMap( configurationMap );
}
