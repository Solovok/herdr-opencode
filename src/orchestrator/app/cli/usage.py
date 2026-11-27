"""CLI commands for usage tracking and budgets."""

import click
from datetime import datetime, timedelta
from decimal import Decimal
from tabulate import tabulate
from app.db.session import SessionLocal
from app.services.usage_service import UsageService


@click.group()
def usage():
    """Usage tracking and budget management."""
    pass


@usage.command()
@click.option('--account-id', help='Filter by account ID')
@click.option('--project-id', help='Filter by project ID')
@click.option('--session-id', help='Filter by session ID')
@click.option('--days', default=7, type=int, help='Number of days to look back')
@click.option('--limit', default=100, type=int, help='Max records to show')
def records(account_id, project_id, session_id, days, limit):
    """Show usage records."""
    db = SessionLocal()
    service = UsageService(db)

    start_time = datetime.utcnow() - timedelta(days=days)

    records = service.get_usage_records(
        account_id=account_id,
        project_id=project_id,
        session_id=session_id,
        start_time=start_time,
        limit=limit
    )

    if not records:
        click.echo("No usage records found")
        return

    table = []
    for r in records:
        total_tokens = (
            (r.tokens_input or 0) +
            (r.tokens_output or 0) +
            (r.tokens_cached or 0) +
            (r.tokens_reasoning or 0)
        )
        cost = f"{r.currency} {r.cost_amount}" if r.cost_amount else "-"
        table.append([
            r.observed_at.strftime("%Y-%m-%d %H:%M"),
            r.account_id or "-",
            r.model_id or "-",
            f"{total_tokens:,}",
            cost,
            r.source
        ])

    click.echo(f"\n=== Usage Records (last {days} days) ===\n")
    click.echo(tabulate(
        table,
        headers=['Time', 'Account', 'Model', 'Tokens', 'Cost', 'Source']
    ))
    click.echo(f"\nShowing {len(records)} records")
    db.close()


@usage.command()
@click.option('--account-id', help='Filter by account ID')
@click.option('--project-id', help='Filter by project ID')
@click.option('--days', default=7, type=int, help='Number of days to look back')
def summary(account_id, project_id, days):
    """Show usage summary with aggregated stats."""
    db = SessionLocal()
    service = UsageService(db)

    start_time = datetime.utcnow() - timedelta(days=days)

    summary = service.get_usage_summary(
        account_id=account_id,
        project_id=project_id,
        start_time=start_time
    )

    click.echo(f"\n{'='*60}")
    click.echo(f"Usage Summary (last {days} days)")
    click.echo(f"{'='*60}\n")

    click.echo(f"Total tokens:   {summary.total_tokens:,}" if summary.total_tokens else "Total tokens:   No data")
    click.echo(f"Total cost:     {summary.currency} {summary.total_cost}" if summary.total_cost else "Total cost:     No data")
    click.echo(f"Total requests: {summary.total_requests:,}")

    if summary.by_provider:
        click.echo(f"\n{'-'*60}")
        click.echo("By Provider")
        click.echo(f"{'-'*60}")
        table = []
        for provider_id, stats in summary.by_provider.items():
            table.append([
                provider_id,
                f"{stats['tokens']:,}",
                f"{stats['cost']:.4f}" if stats['cost'] else "-",
                f"{stats['requests']:,}"
            ])
        click.echo(tabulate(table, headers=['Provider', 'Tokens', 'Cost', 'Requests']))

    if summary.by_model:
        click.echo(f"\n{'-'*60}")
        click.echo("By Model")
        click.echo(f"{'-'*60}")
        table = []
        for model_id, stats in summary.by_model.items():
            table.append([
                model_id,
                f"{stats['tokens']:,}",
                f"{stats['cost']:.4f}" if stats['cost'] else "-",
                f"{stats['requests']:,}"
            ])
        click.echo(tabulate(table, headers=['Model', 'Tokens', 'Cost', 'Requests']))

    click.echo()
    db.close()


@usage.command()
@click.option('--type', 'budget_type', help='Filter by budget type (global/project/session/account)')
@click.option('--active/--all', default=True, help='Show only active budgets')
@click.option('--project-id', help='Filter by project ID')
@click.option('--account-id', help='Filter by account ID')
def budgets(budget_type, active, project_id, account_id):
    """List budgets with current status."""
    db = SessionLocal()
    service = UsageService(db)

    budgets = service.list_budgets(
        budget_type=budget_type,
        is_active=active if active else None,
        project_id=project_id,
        account_id=account_id
    )

    if not budgets:
        click.echo("No budgets found")
        db.close()
        return

    table = []
    for b in budgets:
        status = service.get_budget_status(b.id)

        # Status indicator
        if status.is_hard_threshold_exceeded:
            indicator = click.style("⚠ EXCEEDED", fg='red', bold=True)
        elif status.is_soft_threshold_exceeded:
            indicator = click.style("⚠ Warning", fg='yellow')
        else:
            indicator = click.style("✓ OK", fg='green')

        table.append([
            b.name,
            b.resource_type,
            b.period,
            f"{status.spent_amount:.2f}",
            f"{b.limit_amount:.2f}",
            f"{status.percent_used}%",
            indicator,
            "✓" if b.is_active else "✗"
        ])

    click.echo(f"\n=== Budgets ===\n")
    click.echo(tabulate(
        table,
        headers=['Name', 'Type', 'Period', 'Spent', 'Limit', 'Used', 'Status', 'Active']
    ))
    click.echo(f"\nTotal: {len(budgets)} budgets")
    db.close()


@usage.command()
@click.argument('budget_id')
def budget_info(budget_id):
    """Show detailed budget information."""
    db = SessionLocal()
    service = UsageService(db)

    status = service.get_budget_status(budget_id)
    if not status:
        click.echo(f"Budget '{budget_id}' not found", err=True)
        db.close()
        return

    b = status.budget

    click.echo(f"\n{'='*60}")
    click.echo(f"Budget: {b.name}")
    click.echo(f"{'='*60}\n")

    click.echo(f"ID:          {b.id}")
    click.echo(f"Type:        {b.budget_type} / {b.resource_type}")
    click.echo(f"Period:      {b.period}")

    if b.period_start:
        click.echo(f"Start:       {b.period_start.strftime('%Y-%m-%d %H:%M:%S')}")
    if b.period_end:
        click.echo(f"End:         {b.period_end.strftime('%Y-%m-%d %H:%M:%S')}")

    click.echo(f"\nLimit:       {b.limit_amount} {b.currency or ''}")
    click.echo(f"Spent:       {status.spent_amount}")
    click.echo(f"Reserved:    {status.reserved_amount}")
    click.echo(f"Remaining:   {status.remaining_amount}")
    click.echo(f"Usage:       {status.percent_used}%")

    click.echo(f"\nThresholds:")
    click.echo(f"  Soft:      {b.soft_threshold_percent}%")
    click.echo(f"  Hard:      {b.hard_threshold_percent}%")

    if status.is_hard_threshold_exceeded:
        click.echo(click.style("\n⚠ HARD LIMIT EXCEEDED", fg='red', bold=True))
        click.echo("This budget has exceeded its hard limit!")
    elif status.is_soft_threshold_exceeded:
        click.echo(click.style("\n⚠ Soft limit exceeded", fg='yellow'))
        click.echo(f"Usage is above {b.soft_threshold_percent}% threshold")
    else:
        click.echo(click.style("\n✓ Within limits", fg='green'))

    click.echo(f"\nActive:      {'Yes' if b.is_active else 'No'}")
    click.echo(f"Created:     {b.created_at.strftime('%Y-%m-%d %H:%M:%S')}")

    if b.description:
        click.echo(f"\nDescription: {b.description}")

    click.echo()
    db.close()


@usage.command()
@click.option('--name', prompt=True, help='Budget name')
@click.option('--type', 'budget_type',
              type=click.Choice(['global', 'project', 'session', 'account']),
              prompt=True, help='Budget type')
@click.option('--resource', 'resource_type',
              type=click.Choice(['cost', 'tokens', 'requests']),
              prompt=True, help='Resource type to track')
@click.option('--period',
              type=click.Choice(['day', 'week', 'month', 'lifetime']),
              prompt=True, help='Budget period')
@click.option('--limit', 'limit_amount', type=float, prompt=True, help='Budget limit')
@click.option('--currency', default='USD', help='Currency (for cost budgets)')
@click.option('--soft-threshold', default=80, type=int, help='Soft threshold percent')
@click.option('--hard-threshold', default=100, type=int, help='Hard threshold percent')
@click.option('--project-id', help='Project ID (for project budgets)')
@click.option('--account-id', help='Account ID (for account budgets)')
def create_budget(name, budget_type, resource_type, period, limit_amount,
                  currency, soft_threshold, hard_threshold, project_id, account_id):
    """Create a new budget."""
    from app.schemas.usage import BudgetCreate

    db = SessionLocal()
    service = UsageService(db)

    budget = BudgetCreate(
        name=name,
        budget_type=budget_type,
        resource_type=resource_type,
        period=period,
        limit_amount=Decimal(str(limit_amount)),
        currency=currency if resource_type == 'cost' else None,
        soft_threshold_percent=soft_threshold,
        hard_threshold_percent=hard_threshold,
        project_id=project_id,
        account_id=account_id
    )

    try:
        db_budget = service.create_budget(budget)
        click.echo(click.style(f"\n✓ Budget created successfully!", fg='green'))
        click.echo(f"ID: {db_budget.id}")
        click.echo(f"Name: {db_budget.name}")
        click.echo(f"Limit: {db_budget.limit_amount} {db_budget.currency or ''}")
    except Exception as e:
        click.echo(click.style(f"\n✗ Failed to create budget: {e}", fg='red'), err=True)
    finally:
        db.close()


@usage.command()
@click.argument('account_id')
def quota(account_id):
    """Show account quota status."""
    db = SessionLocal()
    service = UsageService(db)

    quota = service.get_quota_status(account_id)
    if not quota:
        click.echo(f"Account '{account_id}' has no quota or not found", err=True)
        db.close()
        return

    click.echo(f"\n{'='*60}")
    click.echo(f"Quota Status: {account_id}")
    click.echo(f"{'='*60}\n")

    click.echo(f"Type:        {quota.quota_type}")
    click.echo(f"Limit:       {quota.quota_limit:,}" if quota.quota_limit else "Limit:       Unlimited")
    click.echo(f"Used:        {quota.quota_used:,}")

    if quota.quota_remaining is not None:
        click.echo(f"Remaining:   {quota.quota_remaining:,}")

        if quota.percent_used:
            # Progress bar
            bar_width = 40
            filled = int(bar_width * quota.percent_used / 100)
            bar = '█' * filled + '░' * (bar_width - filled)

            if quota.percent_used >= 90:
                color = 'red'
            elif quota.percent_used >= 70:
                color = 'yellow'
            else:
                color = 'green'

            click.echo(f"Usage:       {click.style(bar, fg=color)} {quota.percent_used}%")

    if quota.quota_period:
        click.echo(f"Period:      {quota.quota_period}")

    if quota.quota_reset_at:
        now = datetime.utcnow()
        time_until_reset = quota.quota_reset_at - now
        hours = int(time_until_reset.total_seconds() / 3600)
        click.echo(f"Resets in:   {hours} hours ({quota.quota_reset_at.strftime('%Y-%m-%d %H:%M')})")

    # Warning if quota is high
    if quota.percent_used and quota.percent_used >= 80:
        click.echo(click.style("\n⚠ Quota usage is high!", fg='red' if quota.percent_used >= 90 else 'yellow'))

    click.echo()
    db.close()


@usage.command()
@click.argument('account_id')
@click.confirmation_option(prompt='Are you sure you want to reset this quota?')
def reset_quota(account_id):
    """Manually reset quota for an account."""
    db = SessionLocal()
    service = UsageService(db)

    try:
        reset = service.reset_quota(account_id)
        click.echo(click.style(f"\n✓ Quota reset successfully!", fg='green'))
        click.echo(f"Account:     {account_id}")
        click.echo(f"Reset at:    {reset.reset_at.strftime('%Y-%m-%d %H:%M:%S')}")

        if reset.tokens_used_before_reset:
            click.echo(f"Tokens used: {reset.tokens_used_before_reset:,}")
        if reset.requests_used_before_reset:
            click.echo(f"Requests:    {reset.requests_used_before_reset:,}")

        click.echo()
    except ValueError as e:
        click.echo(click.style(f"\n✗ Error: {e}", fg='red'), err=True)
    finally:
        db.close()


if __name__ == '__main__':
    usage()
