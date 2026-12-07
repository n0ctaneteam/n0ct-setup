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

#include "SummaryPage.h"

#include "SummaryViewStep.h"

#include "Branding.h"
#include "Settings.h"
#include "ViewManager.h"

#include "utils/Gui.h"
#include "utils/Logger.h"
#include "utils/QtCompat.h"
#include "utils/Retranslator.h"
#include "viewpages/ExecutionViewStep.h"

#include <QBoxLayout>
#include <QFrame>
#include <QLabel>
#include <QPushButton>
#include <QScrollArea>
#include <QSizePolicy>

SummaryPage::SummaryPage( Config* config, QWidget* parent )
    : QWidget()
    , m_contentWidget( nullptr )
    , m_scrollArea( new QScrollArea( this ) )
    , m_config( config )
{
    Q_UNUSED( parent )

    this->setObjectName( "summaryStep" );
    this->setAttribute( Qt::WA_TranslucentBackground );
    this->setAutoFillBackground( false );
    this->setStyleSheet( QStringLiteral( "QWidget#summaryStep { background: transparent; }" ) );

    QVBoxLayout* layout = new QVBoxLayout( this );
    layout->setContentsMargins( 0, 0, 0, 0 );

    QLabel* headerLabel = new QLabel( this );
    headerLabel->setObjectName( "summaryTitle" );
    headerLabel->setStyleSheet(
        QStringLiteral( "QLabel#summaryTitle { color: #00d6e6; font-size: 14px; font-weight: 600; padding: 4px 2px 10px 2px; background: transparent; }" ) );
    headerLabel->setWordWrap( true );
    headerLabel->setText( config->message() );
    connect( config, &Config::messageChanged, headerLabel, &QLabel::setText );
    layout->addWidget( headerLabel );
    layout->addWidget( m_scrollArea );

    auto* actionBar = new QHBoxLayout;
    auto* applyStatus = new QLabel( config->applyStatus(), this );
    applyStatus->setObjectName( "summaryApplyStatus" );
    applyStatus->setWordWrap( true );
    applyStatus->setStyleSheet(
        QStringLiteral( "QLabel#summaryApplyStatus { color: #b7b0d0; background: transparent; }" ) );
    actionBar->addWidget( applyStatus, 1 );

    auto* applyAllButton = new QPushButton( tr( "Apply all pending changes" ), this );
    applyAllButton->setObjectName( "summaryApplyAllButton" );
    applyAllButton->setEnabled( !config->applying() );
    applyAllButton->setStyleSheet(
        QStringLiteral(
            "QPushButton#summaryApplyAllButton { color: #f0edff; background: #171b2b; "
            "border: 1px solid #00d6e6; border-radius: 8px; padding: 8px 14px; font-weight: 600; }"
            "QPushButton#summaryApplyAllButton:hover { background: #25213a; }"
            "QPushButton#summaryApplyAllButton:disabled { color: #8b86a2; border-color: #51416b; }" ) );
    actionBar->addWidget( applyAllButton, 0 );
    layout->addLayout( actionBar );

    connect( config->summaryModel(), &QAbstractItemModel::modelReset, this, [ this ]()
    {
        if ( m_viewStep )
        {
            buildWidgets( m_config, m_viewStep );
        }
    } );

    connect( applyAllButton, &QPushButton::clicked, config, &Config::applyPendingChanges );
    connect( config, &Config::applyStatusChanged, applyStatus, &QLabel::setText );
    connect( config, &Config::applyingChanged, applyAllButton, [ applyAllButton ]( bool applying )
    {
        applyAllButton->setEnabled( !applying );
        applyAllButton->setText( applying ? QObject::tr( "Applying…" )
                                           : QObject::tr( "Apply all pending changes" ) );
    } );

    m_scrollArea->setWidgetResizable( true );
    m_scrollArea->setAttribute( Qt::WA_TranslucentBackground );
    m_scrollArea->setAutoFillBackground( false );
    m_scrollArea->viewport()->setAutoFillBackground( false );
    m_scrollArea->viewport()->setStyleSheet( QStringLiteral( "background: transparent;" ) );
    m_scrollArea->setStyleSheet( QStringLiteral( "QScrollArea { background: transparent; border: 0; }" ) );
    m_scrollArea->setHorizontalScrollBarPolicy( Qt::ScrollBarAlwaysOff );
    // If Calamares will grow, then only show scrollbar when it's needed
    // (e.g. when the screen is full).
    m_scrollArea->setVerticalScrollBarPolicy(
        Calamares::Branding::instance()->windowExpands() ? Qt::ScrollBarAsNeeded : Qt::ScrollBarAlwaysOn );
    m_scrollArea->setFrameStyle( QFrame::NoFrame );
    m_scrollArea->setContentsMargins( 0, 0, 0, 0 );
}

static QLabel*
createTitleLabel( const QString& text, const QFont& titleFont )
{
    QLabel* label = new QLabel( text );
    label->setObjectName( "summaryItemTitle" );
    label->setFont( titleFont );
    label->setContentsMargins( 2, 4, 2, 4 );
    label->setStyleSheet(
        QStringLiteral( "QLabel#summaryItemTitle { color: #ff3fa9; background: transparent; border: 0; }" ) );

    return label;
}

static QLabel*
createBodyLabel( const QString& text, const QPalette& bodyPalette )
{
    QLabel* label = new QLabel;
    label->setObjectName( "summaryItemBody" );
    label->setMargin( Calamares::defaultFontHeight() / 2 );
    label->setAutoFillBackground( false );
    label->setPalette( bodyPalette );
    label->setWordWrap( true );
    label->setTextFormat( Qt::RichText );
    label->setSizePolicy( QSizePolicy::Expanding, QSizePolicy::Preferred );
    label->setStyleSheet(
        QStringLiteral( "QLabel#summaryItemBody { color: #ded8f4; background-color: rgba(15, 5, 41, 0.82); border: 1px solid #009cad; border-radius: 9px; padding: 9px; }" ) );
    label->setText( text );
    return label;
}

static QWidget*
createStepWidget( const QString& description, QWidget* innerWidget, const QPalette& palette, const QString& accentColor )
{
    QWidget* w = new QWidget();
    QHBoxLayout* itemBodyLayout = new QHBoxLayout;
    w->setLayout( itemBodyLayout );

    // A narrow alternating accent stripe gives each summary card the cyan /
    // pink glow language from the existing N0ctOS stylesheet.
    itemBodyLayout->addSpacing( Calamares::defaultFontHeight() );
    QFrame* accent = new QFrame( w );
    accent->setFixedWidth( 4 );
    accent->setMinimumHeight( 34 );
    accent->setStyleSheet( QStringLiteral( "QFrame { background-color: %1; border: 0; border-radius: 2px; }" ).arg( accentColor ) );
    itemBodyLayout->addWidget( accent, 0, Qt::AlignTop );
    QVBoxLayout* itemBodyCoreLayout = new QVBoxLayout;
    itemBodyLayout->addLayout( itemBodyCoreLayout );
    Calamares::unmarginLayout( itemBodyLayout );
    itemBodyLayout->setSpacing( 10 );

    itemBodyCoreLayout->addSpacing( Calamares::defaultFontHeight() / 2 );
    if ( innerWidget )
    {
        itemBodyCoreLayout->addWidget( innerWidget );
    }
    else
    {
        itemBodyCoreLayout->addWidget( createBodyLabel( description, palette ) );
    }

    return w;
}

static void
ensureSize( QWidget* parent, QScrollArea* container, Calamares::ViewStep* viewstep )
{
    auto summarySize = container->widget()->sizeHint();
    if ( summarySize.height() > container->size().height() )
    {
        auto enlarge = 2 + summarySize.height() - container->size().height();
        auto widgetSize = parent->size();
        widgetSize.setHeight( widgetSize.height() + enlarge );

        cDebug() << "Summary widget is larger than viewport, enlarge by" << enlarge << "to" << widgetSize;

        emit viewstep->ensureSize( widgetSize );  // Only expand height
    }
}

// Adds a widget for those ViewSteps that want a summary;
// see SummaryPage documentation and also ViewStep docs.
void
SummaryPage::buildWidgets( Config* config, SummaryViewStep* viewstep )
{
    m_config = config;
    m_viewStep = viewstep;
    const int SECTION_SPACING = 12;

    delete m_contentWidget;  // It might have been created previously
    m_contentWidget = new QWidget;
    m_contentWidget->setAttribute( Qt::WA_TranslucentBackground );
    m_contentWidget->setAutoFillBackground( false );
    m_contentWidget->setStyleSheet( QStringLiteral( "background: transparent;" ) );
    m_layout = new QVBoxLayout( m_contentWidget );
    Calamares::unmarginLayout( m_layout );

    QFont titleFont = font();
    titleFont.setWeight( QFont::Light );
    titleFont.setPointSize( Calamares::defaultFontSize() * 2 );

    QPalette bodyPalette( palette() );
    bodyPalette.setColor( WindowBackground, palette().window().color().lighter( 108 ) );

    const auto* model = config->summaryModel();
    const auto rowCount = model->rowCount();

    for ( int row = 0; row < rowCount; row++ )
    {
        const auto rowIndex = model->index( row );
        QString title = model->data( rowIndex, SummaryModel::TitleRole ).toString();
        QString text = model->data( rowIndex, SummaryModel::MessageRole ).toString();
        QWidget* widget = model->data( rowIndex, SummaryModel::WidgetRole ).value< QWidget* >();

        if ( text.isEmpty() && !widget )
        {
            continue;
        }

        if ( row > 0 )
        {
            m_layout->addSpacing( SECTION_SPACING );
        }

        const QString accentColor = row % 2 == 0 ? QStringLiteral( "#00d6e6" )
                                                   : QStringLiteral( "#ff3fa9" );
        m_layout->addWidget( createTitleLabel( title, titleFont ) );
        m_layout->addWidget( createStepWidget( text, widget, bodyPalette, accentColor ) );
    }
    m_layout->addStretch();

    m_scrollArea->setWidget( m_contentWidget );
    ensureSize( this, m_scrollArea, viewstep );
}

void
SummaryPage::cleanup()
{
    delete m_contentWidget;
    m_contentWidget = nullptr;
}
