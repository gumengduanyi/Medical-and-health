"""Request-local member boundary shared by ORM reads, writes and AI context."""
from contextvars import ContextVar
from dataclasses import dataclass
from hashlib import sha256


@dataclass(frozen=True)
class MemberScope:
    owner_id: str
    member_id: str


CURRENT_MEMBER = ContextVar('current_health_member', default=None)


def self_member_id(owner_id):
    return 'member_' + sha256(owner_id.encode()).hexdigest()[:24]


def session_scope_key(owner_id):
    scope = CURRENT_MEMBER.get()
    if scope is not None:
        if scope.owner_id != owner_id:
            raise PermissionError('Account does not match selected member')
        return owner_id + ':' + scope.member_id
    return owner_id
