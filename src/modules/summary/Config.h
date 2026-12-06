/* === This file is part of Calamares - <https://calamares.io> ===
 *
 *   SPDX-FileCopyrightText: 2019-2020, Adriaan de Groot <groot@kde.org>
 *   SPDX-FileCopyrightText: 2020, Camilo Higuita <milo.h@aol.com>
 *   SPDX-License-Identifier: GPL-3.0-or-later
 *
 *   Calamares is Free Software: see the License-Identifier above.
 *
 */

#ifndef SUMMARY_CONFIG_H
#define SUMMARY_CONFIG_H

#include "SummaryModel.h"

#include "viewpages/ViewStep.h"

#include <QMetaObject>
#include <QPointer>

class Config : public QObject
{
    Q_OBJECT

    ///@brief Name of this summary (generally, "Summary")
    Q_PROPERTY( QString title READ title NOTIFY titleChanged )
    ///@brief Description of what the summary means
    Q_PROPERTY( QString message READ message NOTIFY messageChanged )

    Q_PROPERTY( QAbstractListModel* summaryModel READ summaryModel CONSTANT FINAL )
    Q_PROPERTY( QString applyStatus READ applyStatus NOTIFY applyStatusChanged FINAL )
    Q_PROPERTY( bool applying READ applying NOTIFY applyingChanged FINAL )

public:
    explicit Config( QObject* parent = nullptr );

    ///@brief Include widgets in the model?
    enum class Widgets
    {
        Disabled,
        Enabled
    };

    static Calamares::ViewStepList stepsForSummary( const Calamares::ViewStep* upToHere );

    ///@brief Called later, to load the model once all viewsteps are there
    void collectSummaries( const Calamares::ViewStep* upToHere, Widgets withWidgets );
    ///@brief Clear the model of steps (to avoid dangling widgets)
    void clearSummaries();
    Q_INVOKABLE void applyPendingChanges();

    QAbstractListModel* summaryModel() const { return m_summary; }
    QString applyStatus() const { return m_applyStatus; }
    bool applying() const { return m_applying; }

    QString title() const { return m_title; }
    QString message() const { return m_message; }

private:
    void retranslate();

    SummaryModel* m_summary;

    QString m_title;
    QString m_message;

Q_SIGNALS:
    void titleChanged( QString title );
    void messageChanged( QString message );
    void applyStatusChanged( QString status );
    void applyingChanged( bool applying );

private Q_SLOTS:
    void onPendingTargetApplyFinished( bool success, const QString& message );

private:
    void setApplyStatus( const QString& message );
    void runNextPendingApply();

    QList< QPointer< QObject > > m_pendingApplyTargets;
    QPointer< QObject > m_currentApplyTarget;
    QMetaObject::Connection m_pendingApplyConnection;
    int m_pendingApplyIndex = 0;
    bool m_applying = false;
    QString m_applyStatus;
};
#endif
