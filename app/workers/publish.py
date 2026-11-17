"""Agent 5 · Publishing (Milestone 4). Runs in its own process with its own YouTube credentials.

Private resumable upload, persist the session reference before sending media, reconcile lost
responses before retrying, and schedule only when scheduler_state allows it.
"""
