"""
Raises: []
"""

import re

from app import consts
from app.model import inp
from app.model import spc


def __request_headers(request_headers: dict, request_spec: spc.Request) -> dict:
    headers = {}
    for key, spec in request_spec.headers.items():
        value = request_headers.get(f'yac-{key.replace("_","-").lower()}', None)
        if value is not None and re.fullmatch(spec.pattern, value):
            headers[key] = value
        else:
            headers[key] = spec.default
    return headers


def _env() -> dict:
    return {"env": consts.ENV.env}


def get_env_only() -> dict:
    """The props of the specs' `request`, `repo` and `auth` sections."""
    return _env()


def _base(op: inp.OperationRequest, request_spec: spc.Request) -> dict:
    return {
        **_env(),
        "request": {
            "ip": op.request_ip,
            "headers": __request_headers(op.request_headers, request_spec),
        },
        "user": dict(op.user),
    }


def effective_name(op: inp.OperationRequest) -> str | None:
    """The name the entity has after the operation."""
    return op.entity.name if op.entity and op.entity.name else op.name


def _new_name(op: inp.OperationRequest) -> str | None:
    return None if op.entity is None else op.entity.name


def _with_perms(base: dict, perms: list[str]) -> dict:
    return {**base, "user": {**base["user"], "perms": perms}}


def get_types(
    op: inp.OperationRequest, request_spec: spc.Request, context: dict | None = None
) -> dict:
    return {"context": context or {}, **_base(op, request_spec)}


def get_action(
    op: inp.OperationRequest,
    request_spec: spc.Request,
    *,
    context: dict | None = None,
    perms: list[str] | None = None,
    old_data: dict | None = None,
    new_data: dict | None = None,
) -> dict:
    return {
        "context": context or {},
        **_with_perms(_base(op, request_spec), perms or []),
        "operation": op.operation,
        "actions": op.actions,
        "type": op.type_name,
        # For a copy/link this is the source entity.
        "old": {"name": op.name or _source_name(op), "data": old_data or {}},
        "new": {"name": _new_name(op), "data": new_data or {}},
        "name": effective_name(op),
    }


def _source_name(op: inp.OperationRequest) -> str | None:
    if isinstance(op.entity, inp.CopyEntity):
        return op.entity.copy_name
    if isinstance(op.entity, inp.LinkEntity):
        return op.entity.link_name
    return None


def get_log(
    op: inp.OperationRequest,
    request_spec: spc.Request,
    data: dict | None = None,
    *,
    context: dict | None = None,
    perms: list[str] | None = None,
) -> dict:
    return {
        "context": context or {},
        **_with_perms(_base(op, request_spec), perms or []),
        "type": op.type_name,
        "old": {"name": op.name, "data": data or {}},
        "name": op.name,
    }


def get_links_base(
    op: inp.OperationRequest, request_spec: spc.Request, context: dict | None = None
) -> dict:
    """
    The per-request portion of link props; `app.lib.links` shallow-extends it
    per entity with `old`/`name`/`user.perms`.
    """
    return {"context": context or {}, **_base(op, request_spec), "type": op.type_name}


def get_roles_base(
    op: inp.OperationRequest, request_spec: spc.Request, context: dict | None = None
) -> dict:
    """
    The per-request portion of role props — everything that does not depend
    on the current entity. Callers iterating over many entities can build
    this once and shallow-extend it per entity, avoiding the repeated
    headers regex sweep and user/env dict construction.
    """
    return {
        "context": context or {},
        **_base(op, request_spec),
        "operation": op.operation,
        "actions": op.actions,
        "type": op.type_name,
    }


def get_roles(
    op: inp.OperationRequest,
    request_spec: spc.Request,
    old_data: None | dict,
    *,
    source_name: str | None = None,
    context: dict | None = None,
) -> dict:
    """
    With `source_name`, the props describe the stored entity of that name on
    its own: `name` and `old.name` are the source name and there is no `new`
    name. This is how the rights on the source of a rename / copy / link are
    evaluated (see `lib.repo.get_entities`), so a role that is scoped on
    `name` can never be satisfied by the name of the target alone.
    """
    alone = source_name is not None
    return {
        **get_roles_base(op, request_spec, context),
        "old": {
            "name": source_name if alone else op.name,
            "data": old_data or {},
        },
        "new": {"name": None if alone else _new_name(op)},
        "name": source_name if alone else effective_name(op),
    }


def get_limits_base(
    op: inp.OperationRequest, request_spec: spc.Request, context: dict
) -> dict:
    """
    The per-request portion of limit props — everything that does not depend
    on the entity currently being scanned. The aggregation loop shallow-
    extends this once per scanned entity with its own `old`/`name` keys.

    `new` (the entity being created/changed) is constant across the scan and
    is added by the caller (`lib.limits`) once.
    """
    return {
        "context": context,
        **_base(op, request_spec),
        "operation": op.operation,
        "type": op.type_name,
    }


def get_namegen(
    op: inp.OperationRequest,
    request_spec: spc.Request,
    old_list: list[str],
    new_data: None | dict,
    context: dict | None = None,
) -> dict:
    return {
        "context": context or {},
        **_base(op, request_spec),
        "operation": op.operation,
        "actions": op.actions,
        "type": op.type_name,
        # `name` is the source of a copy/link, None for a new entity.
        "old": {"list": old_list, "name": op.name or _source_name(op)},
        "new": {"data": new_data or {}},
    }


def get_schema(
    op: inp.OperationRequest,
    request_spec: spc.Request,
    old_data: None | dict,
    perms: list[str],
    new_data: None | dict,
    context: dict,
) -> dict:
    return {
        "context": context,
        **_with_perms(_base(op, request_spec), perms),
        "operation": op.operation,
        "actions": op.actions,
        "type": op.type_name,
        "old": {"name": op.name, "data": old_data or {}},
        "new": {"name": _new_name(op), "data": new_data or {}},
        "name": effective_name(op),
    }
