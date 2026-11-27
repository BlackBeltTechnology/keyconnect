"""Sharing (share-requests): asks, gifts, queue, sharing settings, bound clamps, app events outbox.

Cross-WP entry points (call inside your transaction; effects follow its commit):
- `end_ties(session, user_id, reason)` (frozen): identity group change.
- `end_ties_with(session, user_id, group_id)`: identity, an ask-only group lost.
- `account_gone(session, account_id, reason)`: account disconnected or removed.
- `refresh_queue(session, user_id)`: own accounts changed (a new account joins after the last own item).
- `apply_bounds(session, group_id)`: group sharing rules changed (lowered bounds clamp stored values).
- `notify.emit(...)` (frozen): app events.
"""

from .clamp import apply_bounds
from .queue import ensure as refresh_queue
from .ties import account_gone, end_ties, end_ties_with

__all__ = ["account_gone", "apply_bounds", "end_ties", "end_ties_with", "refresh_queue"]
