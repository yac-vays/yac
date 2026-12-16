"""
Raises: [app.model.err.RepoError, app.model.err.RepoSpecsError]
"""

import re
from functools import lru_cache

from app import consts
from app.lib import j2
from app.lib import locs
from app.lib import perms
from app.lib import plugin
from app.lib import props
from app.lib import specs as _specs
from app.lib import yaml
from app.lib.cache import keyed_alru_cache
from app.model.err import RepoClientError
from app.model.err import RepoError
from app.model.err import RepoSpecsError
from app.model.inp import CopyEntity
from app.model.inp import LinkEntity
from app.model.inp import OperationRequest
from app.model.out import DetailedEntity
from app.model.out import ListedEntity
from app.model.int import Entity
from app.model.plg import IRepo
from app.model.plg import IRepoSession
from app.model.spc import Specs
from app.model.spc import Type

repo_plugin = plugin.get_module("repo", _specs.get_repo_plugin())
handler: IRepo = repo_plugin.handler


@lru_cache(maxsize=10000)
def _parse_yaml_dict(yaml_text: str) -> dict:
    """
    Content-keyed YAML->dict cache. Lives outside `__lookup_entities`
    (which is keyed on the repo hash) so commits do not force a re-parse
    of entities whose YAML content has not changed.

    The result is shared: callers must copy it before handing it out.
    """
    return yaml.load_as_dict_fast(yaml_text)


@keyed_alru_cache(
    # Everything but the session (args[5]).
    key_fn=lambda *args: (*args[:5], *args[6:]),
    maxsize=10000,
    # Entities (and the parsed YAML dicts they embed) are mutable; hand each
    # caller its own deep copy so concurrent requests cannot corrupt the cache.
    copy_result=True,
)
async def __lookup_entities(
    repo_hash: str,
    type_name: str,
    old_name: str | None,
    new_name: str | None,
    type_exists: bool,
    rpo: IRepoSession,
    check_link_target: bool = False,
) -> tuple[Entity, Entity]:
    del repo_hash  # only required to scope the cache to a repo state

    old = Entity(name=old_name)
    new = Entity(name=new_name)

    if type_exists:
        if old.name is not None:
            if await rpo.exists(type_name, old.name):
                old.exists = True
                old.is_link = await rpo.is_link(type_name, old.name)
                old.link = (
                    await rpo.get_link(type_name, old.name) if old.is_link else None
                )
                old.yaml = await rpo.get(type_name, old.name)
                if check_link_target:
                    old.is_link_target = await rpo.is_link_target(
                        type_name, old.name
                    )
        if new.name is not None:
            if await rpo.exists(type_name, new.name):
                new.exists = True
                new.is_link = await rpo.is_link(type_name, new.name)

    if old.yaml is not None:
        try:
            # Copied with the entity (`copy_result` above).
            old.data = _parse_yaml_dict(old.yaml)
        except yaml.YAMLError as error:
            raise RepoError(
                f"Failed to parse YAML of {type_name} {old.name}: {error}"
            ) from error

    return old, new


def parse_data(yaml_text: str) -> dict:
    """
    Best-effort parse of an entity's YAML into a dict (an own copy), reusing
    the content-keyed parse cache. Returns an empty dict if it cannot be
    parsed, so callers that aggregate over many entities (e.g. `lib.limits`)
    never fail on a single malformed file.
    """
    try:
        return yaml.copy_data(_parse_yaml_dict(yaml_text))
    except yaml.YAMLError:
        return {}


@keyed_alru_cache(
    key_fn=lambda repo_hash, type_name, rpo: (repo_hash, type_name), maxsize=8
)
async def read_type(
    repo_hash: str, type_name: str, rpo: IRepoSession
) -> dict[str, tuple[str, str | None]]:
    """
    All entities of the type in the repo state `repo_hash`, sorted by name:
    their YAML (links followed) and the name of the entity they link to
    (None for a regular one), see `IRepoSession.get_all`.

    One bulk read per type and repo state instead of several reads per
    entity. The result is shared between the requests: not to be modified.
    """
    del repo_hash  # only required to scope the cache to a repo state
    return dict(sorted((await rpo.get_all(type_name)).items()))


async def get_entities(
    hash: str,
    rpo: IRepoSession,
    op: OperationRequest,
    specs: Specs,
    *,
    active_roles: list[perms.ActiveRole] | None = None,
) -> tuple[Entity, Entity, list[str]]:
    """
    Try to collect data about the entity referred to in this OperationRequest.
    Should not fail even if the provided data is nonsense.

    The caller must pass an `IRepoSession` whose `details` already match
    `specs.repo.details` — typically obtained via
    `untyped.session(s.repo.details if s.type else {})`.

    `active_roles` may be passed by callers that iterate over many entities
    (e.g. the list endpoint) so the user-only role prefilter runs only once
    per request rather than once per entity.
    """

    old_name = None
    new_name = None

    if op.operation == "create":
        new_name = None if op.entity is None else op.entity.name
        if op.entity and isinstance(op.entity, CopyEntity):
            old_name = op.entity.copy_name
        if op.entity and isinstance(op.entity, LinkEntity):
            old_name = op.entity.link_name
    elif op.operation == "edit":
        old_name = op.name
        new_name = None if op.entity is None else op.entity.name
    else:  # read, delete, arbitrary
        old_name = op.name

    # Links to an entity dangle once it is renamed or deleted.
    moves_away = op.operation == "delete" or (
        op.operation == "edit" and new_name not in (None, old_name)
    )
    old, new = await __lookup_entities(
        hash,
        op.type_name,
        old_name,
        new_name,
        specs.type is not None,
        rpo,
        moves_away,
    )
    if active_roles is None:
        active_roles = await perms.get_active_role_set(op, specs)

    # The roles as evaluated for the request as a whole: `name` is the target
    # name of a create / rename / copy / link (see docs: specs/j2.md).
    p = await perms.get_from_roles(
        op, specs, old.data or {}, active_roles=active_roles
    )

    if op.operation == "create":
        # A copy / link always has a source, also when the target name is
        # generated later (`new_name` is None).
        two_entities = old_name is not None
    else:
        two_entities = new_name not in (None, old_name)

    if not two_entities:
        # Only one entity is involved (a plain create, or an operation on the
        # stored entity without a new name).
        if old_name is not None:
            old.perms = p
        if new_name is not None:
            new.perms = p
        return old, new, p

    # A rename, copy or link involves TWO entities: the stored source and the
    # target name. Roles scoped on `name` only say something about the
    # target, so the rights on the source are evaluated separately, as if the
    # request referred to the source alone. Otherwise a user could move,
    # copy or link ANY entity into a name scope they have rights for.
    old.perms = await perms.get_from_roles(
        op,
        specs,
        old.data or {},
        active_roles=active_roles,
        source_name=old_name,
    )
    new.perms = p
    if op.operation == "edit":
        # A rename is an edit of the source: everything but the `add` of the
        # new name (validator plugin `perms`) is decided by the rights on it.
        return old, new, old.perms
    return old, new, p


async def get_entity_for_list(
    entity_name: str,
    stored: tuple[str, str | None],
    base_props: dict,
    active_roles: list[perms.ActiveRole],
    signature: tuple | None = None,
) -> tuple[Entity, list[str]]:
    """
    List-endpoint specialisation of `get_entities` for an entity as
    `read_type` gave it (`stored`): assumes a read operation with no entity
    payload and uses the pre-built `base_props` + pre-filtered `active_roles`
    to compute perms without rebuilding the per-request props skeleton. With
    a `signature` (`perms.list_signature`), perms are reused between requests.
    """
    yaml_text, link = stored
    try:
        data = yaml.copy_data(_parse_yaml_dict(yaml_text))
    except yaml.YAMLError as error:
        raise RepoError(
            f"Failed to parse YAML of {entity_name}: {error}"
        ) from error
    old = Entity(
        name=entity_name,
        exists=True,
        is_link=link is not None,
        link=link,
        yaml=yaml_text,
        data=data,
    )
    p = await perms.get_from_roles_for_entity(
        base_props,
        active_roles,
        entity_name,
        data,
        signature=signature,
        yaml_text=yaml_text,
    )
    return old, p


def _options(entity: Entity, type_spec: Type | None) -> dict:
    options = {}
    if type_spec is not None:
        data = entity.data or {}
        for o in type_spec.options:
            if o.name.startswith("#"):
                # data-loc (e.g. `#/spec/users`) for values below the top level
                value = locs.extract(o.name, data)
                if value is not None or o.default is not None:
                    options[o.name] = o.default if value is None else value
            elif o.name in data or o.default is not None:
                options[o.name] = data.get(o.name, o.default)
    return options


def to_listed_entity(
    entity: Entity, p: list[str], type_spec: Type | None
) -> ListedEntity:
    return ListedEntity(
        name=entity.name or "",
        link=entity.link if entity.is_link else None,
        options=_options(entity, type_spec),
        perms=p,
    )


def to_detailed_entity(
    entity: Entity, p: list[str], entity_hash: str, type_spec: Type | None
) -> DetailedEntity:
    return DetailedEntity(
        name=entity.name or "",
        link=entity.link if entity.is_link else None,
        options=_options(entity, type_spec),
        data=entity.data or {},
        yaml=yaml.normalize(entity.yaml) if entity.yaml else entity.yaml,
        perms=p,
        hash=entity_hash,
    )


async def gen_name(
    op: OperationRequest, s: Specs, old_list: list[str], new_data: dict
) -> str:
    namegen_props = props.get_namegen(op, s.request, old_list, new_data, s.context)
    if s.type is None:
        raise RepoClientError("Type is not defined")
    try:
        name = await j2.render_print(s.type.name_generator, namegen_props)
    except j2.J2Error as error:
        raise RepoSpecsError(f"In types name_generator: {error}") from error

    if not re.fullmatch(consts.NAME_PATTERN, name) or not re.fullmatch(
        s.type.name_pattern, name
    ):
        raise RepoSpecsError(
            f"Generated name '{name}' does not match the general name pattern"
            f" or the type's name_pattern '{s.type.name_pattern}'"
        )
    if name in old_list:
        raise RepoSpecsError(
            f"Generated name '{name}' already exists for type {op.type_name}"
        )

    return name
