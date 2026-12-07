/* === This file is part of Calamares - <https://calamares.io> ===
 *
 *   SPDX-FileCopyrightText: 2014 Teo Mrnjavac <teo@kde.org>
 *   SPDX-License-Identifier: GPL-3.0-or-later
 *
 *   Calamares is Free Software: see the License-Identifier above.
 *
 */

#include "ProgressTreeView.h"

#include "ProgressTreeDelegate.h"

#include "Branding.h"
#include "ViewManager.h"

ProgressTreeView::ProgressTreeView( QWidget* parent )
    : QListView( parent )
{
    this->setObjectName( "sidebarMenuApp" );
    setFrameShape( QFrame::NoFrame );
    setContentsMargins( 0, 0, 0, 0 );

    // The sidebar is intentionally a wheel/trackpad-scrolling list. Native
    // scrollbars consume valuable space in the narrow panel and are not part
    // of the N0ctOS sidebar design.
    setVerticalScrollBarPolicy( Qt::ScrollBarAlwaysOff );
    setHorizontalScrollBarPolicy( Qt::ScrollBarAlwaysOff );

    setSelectionMode( QAbstractItemView::NoSelection );
    setDragDropMode( QAbstractItemView::NoDragDrop );
    setAcceptDrops( false );

    setItemDelegate( new ProgressTreeDelegate( this ) );

    QPalette plt = palette();
    plt.setColor( QPalette::Base,
                  Calamares::Branding::instance()->styleString( Calamares::Branding::SidebarBackground ) );
    setPalette( plt );
}


ProgressTreeView::~ProgressTreeView() {}


void
ProgressTreeView::setModel( QAbstractItemModel* model )
{
    if ( ProgressTreeView::model() )
    {
        return;
    }

    QListView::setModel( model );

    connect( Calamares::ViewManager::instance(),
             &Calamares::ViewManager::currentStepChanged,
             this,
             &ProgressTreeView::update,
             Qt::UniqueConnection );

    connect( this,
             &QListView::clicked,
             this,
             [ this ]( const QModelIndex& index )
             {
                 if ( auto* manager = Calamares::ViewManager::instance() )
                 {
                     manager->navigateToStep( index.row() );
                 }
             } );
}

void
ProgressTreeView::update()
{
    viewport()->update();
}
