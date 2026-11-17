"""Job queue: atomic claims with expiring leases (Milestone 2, Implementation Guide §3.2-3.4).

Claim with SELECT ... FOR UPDATE SKIP LOCKED, renew long leases, accept a completion only with the
current claim token, register outputs and enqueue the next stage in one transaction, retry transient
failures with capped exponential backoff, and route blockers to their owner.
"""
