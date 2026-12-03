import enum
import re
from datetime import datetime
from typing import Any
from typing import Literal, Callable
from typing_extensions import Annotated
from typing_extensions import Any

from pydantic import BaseModel, Field, field_validator, model_validator

from app import consts

#
# User
#


class Permission(str, enum.Enum):
    """
    Permission flags. See https://yac-vays.github.io/yac/specs/perms for the
    full reference.
    """

    READ = "see"
    CREATE = "add"
    RENAME = "rnm"
    COPY = "cpy"
    LINK = "lnk"
    EDIT = "edt"
    CLEANUP = "cln"
    DELETE = "del"
    RUNACTION = "act"
    ADMINISTER = "adm"


class User(BaseModel):
    """
    Note that data in `token` strongly depends on the OpenID Connect
    provider and should not be used directly (except for in the *specs*).
    """

    name: Annotated[str, Field(examples=["user73"])]
    email: Annotated[str, Field(examples=["user73@example.com"])]
    full_name: Annotated[str, Field(examples=["John Doe"])]
    token: dict = {}


#
# Entity
#


class Log(BaseModel):
    name: str
    message: str
    time: Annotated[
        str,
        Field(description="Should contain a parsable date/time string"),
    ]
    progress: Annotated[
        int | None,
        Field(
            description="Can indicate a progress for this name (from 0 to 100)",
            ge=0,
            le=100,
        ),
    ] = None
    problem: Annotated[
        bool | None,
        Field(description="Can indicate if a problem exists (true/false)"),
    ] = None
    has_content: Annotated[
        bool,
        Field(
            description=(
                "Whether the log provides a content document (e.g. a YAML file or"
                " a Markdown text), fetched on demand from"
                " `/entity/{type}/{name}/logs/{log}/content`"
            ),
        ),
    ] = False


class LogContent(BaseModel):
    """
    The content document of a log (see `Log.has_content`).
    """

    name: Annotated[str, Field(description="Name of the log")]
    time: Annotated[
        str,
        Field(description="Should contain a parsable date/time string (or be empty)"),
    ] = ""
    content: Annotated[str, Field(description="The document, as text")]


class Entity(BaseModel):
    name: str


class ListedEntity(Entity):
    """
    An entity as it will be listed, including some preview options.
    """

    link: Annotated[
        str | None,
        Field(
            description=(
                "Contains the name of the entity where this one is linked to or null if"
                " it is not linked"
            )
        ),
    ] = None
    options: Annotated[
        dict,
        Field(
            description=(
                "Some options of this entity for the list preview (including the"
                " defaults for undefined options)"
            )
        ),
    ] = {}
    links: Annotated[
        dict[str, str],
        Field(
            description=(
                "The rendered URLs of the type's `links`, keyed by link name (links"
                " rendering to nothing are left out)"
            )
        ),
    ] = {}
    perms: list[Permission | str] = ["see"]


class EntityList(BaseModel):
    hash: Annotated[str, Field(description=consts.DESC_HASH)]
    list: list[ListedEntity]


class DetailedEntity(ListedEntity):
    """
    An entity as it will be returned with all its data.
    """

    data: Annotated[
        dict,
        Field(
            description=(
                "All data that this entity has defined (as stored, without"
                " schema defaults)"
            )
        ),
    ] = {}
    yaml: Annotated[
        str | None,
        Field(
            description=(
                "The YAML data in the layout YAC writes (same data and comments"
                " as stored); valid as `yaml_old`, like the raw text"
            )
        ),
    ] = None
    hash: Annotated[str, Field(description=consts.DESC_HASH)]


#
# Data
#


class Diff(BaseModel):
    name: Annotated[str, Field(description="Name of the (new) entity")]
    hash: Annotated[str, Field(description=consts.DESC_HASH)]
    patch: Annotated[
        str, Field(description="Patch that reflects the changes done on the entity.")
    ]


class Schema(BaseModel):
    """
    A generated schema (depending on data and definitions) that describes
    the possible options that can be set by the current user for a particular
    entity.

    It's in the format of a JSONForms and consisting of two separate schemata
    and the data.

    **Note**: The schemata are generated upon the data, so they might change
    when data changes. So make sure you regenerate them for changing data to
    always have the most correct schemata.

    All `description` keys within the json_schema are markdown formatted strings.
    """

    json_schema: Annotated[
        dict,
        Field(
            description="The data structure (json-schema.org Draft-7)",
            examples=[{"type": "object", "properties": {"owner": {"type": "string"}}}],
        ),
    ]
    ui_schema: Annotated[
        dict,
        Field(
            description="The form representation (jsonforms.io)",
            examples=[{"type": "Control", "scope": "#/properties/owner"}],
        ),
    ]
    data: Annotated[
        dict,
        Field(
            description="""The data used to build the schemas and validate against it.
For the different types of operations, this has different sources.

- NewEntity: `entity.yaml`
- CopyEntity: `{}`
- LinkEntity: `{}`
- UpdateEntity: The existing data **merged** with `entity.data`!
- ReplaceEntity: `entity.yaml_new`""",
            examples=[{"owner": "Bender"}],
        ),
    ] = {}
    valid: Annotated[
        bool,
        Field(description="If the data was valid according to the `json_schema`"),
    ] = False
    message: Annotated[
        str | None,
        Field(
            description=(
                "The explanation why the validation failed (if `valid` is `false`)"
            ),
            examples=["23 is not of type 'string'"],
        ),
    ] = None
    validator: Annotated[
        str,
        Field(
            description=(
                "The validator component that caused the message (if `valid` is"
                " `false`)"
            ),
            examples=["format", "additionalProperties"],
        ),
    ] = ""
    json_schema_loc: Annotated[
        str,
        Field(
            description=(
                "Location in the json_schema where the validation failed (if `valid` is"
                " `false`)"
            ),
            examples=["#/properties/abc"],
        ),
    ] = ""
    data_loc: Annotated[
        str,
        Field(
            description=(
                "Location in the data where the validation failed (if `valid` is"
                " `false`)"
            ),
            examples=["#/abc"],
        ),
    ] = ""
    yaml: Annotated[
        str,
        Field(
            description=(
                "The canonical (ruamel-normalized) YAML representation of `data`,"
                " with the original comments/quoting/key-order preserved. Empty for"
                " operations that do not produce writable data (read/copy/link). The"
                " frontend uses this to keep a YAML editor in sync with the form"
                " without having to re-implement YAC's YAML serialization."
            ),
            examples=["---\nowner: Bender\n"],
        ),
    ] = ""


class Request(BaseModel):
    valid: Annotated[
        bool,
        Field(description="If the requested operation is valid and permitted."),
    ] = False
    message: Annotated[
        str | None,
        Field(
            description=(
                "The explanation why the validation of the request failed (if `valid`"
                " is `false`)"
            ),
            examples=["Action 'blub' is not defined"],
        ),
    ] = None


class LimitUsage(BaseModel):
    """
    The computed state of one `limits` rule for the current operation, suited
    for display in the UI (e.g. "3/5 used"). `used` already includes the
    contribution of the entity being created/changed.
    """

    title: Annotated[
        str,
        Field(description="The limit's title", examples=["VMs per owner"]),
    ]
    used: Annotated[
        float,
        Field(
            description="The summed value, including the incoming entity",
            examples=[3],
        ),
    ]
    max: Annotated[
        float,
        Field(description="The cap for this group", examples=[5]),
    ]
    ok: Annotated[
        bool,
        Field(description="Whether `used` is still within `max`"),
    ] = True
    path: Annotated[
        str | None,
        Field(
            description=(
                "Data-loc of the entity-data property this limit relates to"
                " (copied from the limit spec; same `#/key/subkey` syntax as"
                " `data_loc`, e.g. `#/cpus`). Lets a UI anchor the usage next"
                " to the matching field; null when the limit is not tied to a"
                " single field."
            ),
            examples=["#/cpus"],
        ),
    ] = None


class ValidationResult(BaseModel):
    schemas: Schema
    request: Request
    usages: Annotated[
        list[LimitUsage],
        Field(
            description=(
                "Current usage of every `limits` rule that applies to this"
                " operation (for UI display such as \"3/5 used\")"
            )
        ),
    ] = []
    perms: Annotated[
        list[str],
        Field(
            description=(
                "The user's (expanded) permissions for this entity, e.g. so a"
                ' UI can offer the "adm" admin override where applicable'
            )
        ),
    ] = []


#
# Type
#


# `{N}` in `TypeOptionAliasPattern.tooltip`: capture group N of `match`.
_TOOLTIP_GROUP = re.compile(r"\{(\d+)\}")
# Inline flags at group start, e.g. `(?i)`, `(?i:...)`, `(?-i:...)`.
_INLINE_FLAGS = re.compile(r"[aiLmsux]*(?:-[aiLmsux]+)?[):]")


def _js_incompatible_group(rest: str) -> str | None:
    """`_js_incompatible` for a group starting with `(?` followed by `rest`."""
    if rest[:1] == "P":
        return "(?P (use numbered groups)"
    if rest[:1] in ("#", ">"):
        return f"(?{rest[:1]}"
    flags = _INLINE_FLAGS.match(rest)
    if flags and flags.group(0) not in (":", ")"):
        return f"(?{flags.group(0)} (inline flags)"
    return None


def _js_incompatible(pattern: str) -> str | None:
    """
    The first construct in `pattern` that Python's `re` accepts but a browser
    (JavaScript `RegExp`, where VAYS evaluates the pattern) does not or
    interprets differently, or None. Escapes and character classes are
    skipped, so `\\(?P` or `[(?P]` are fine.
    """
    i = 0
    in_class = False
    while i < len(pattern):
        char = pattern[i]
        if char == "\\":
            if not in_class and pattern[i + 1 : i + 2] in ("A", "Z"):
                return f"\\{pattern[i + 1]} (use ^ and $)"
            i += 2
            continue
        if in_class:
            in_class = char != "]"
        elif char == "[":
            # Python takes a `]` right after `[` / `[^` as a literal, JS as
            # the end of an empty class.
            start = i + 2 if pattern[i + 1 : i + 2] == "^" else i + 1
            if pattern[start : start + 1] == "]":
                return "a ] first in a character class (write \\])"
            in_class = True
            i = start
            continue
        elif char == "(" and pattern[i + 1 : i + 2] == "?":
            construct = _js_incompatible_group(pattern[i + 2 :])
            if construct is not None:
                return construct
        elif char in "*+?}" and pattern[i + 1 : i + 2] == "+":
            return f"{char}+ (possessive quantifier)"
        i += 1
    return None


class TypeOptionAliasPattern(BaseModel):
    """
    An alias for every value of an option that matches a regular expression
    (e.g. one logo for all `ubuntu-*` values). Evaluated by the UI, so the
    pattern must be valid in Python and JavaScript alike.
    """

    match: Annotated[
        str,
        Field(
            description=(
                "Regular expression the whole value must match (implicitly"
                " anchored). Numbered capture groups can be used in `tooltip`."
            ),
            examples=["ubuntu-(.+)"],
        ),
    ]
    alias: Annotated[
        str,
        Field(description="Markdown formatted string shown instead of the value"),
    ]
    tooltip: Annotated[
        str,
        Field(
            description=(
                "Plain text shown when hovering the alias; `{0}` is the value,"
                " `{1}`, `{2}`, ... its capture groups. Empty: no tooltip."
            ),
            examples=["Ubuntu {1}"],
        ),
    ] = "{0}"

    @field_validator("match")
    @classmethod
    def _valid_match(cls, value: str) -> str:
        try:
            re.compile(value)
        except re.error as error:
            raise ValueError(f"invalid regular expression: {error}") from error
        construct = _js_incompatible(value)
        if construct is not None:
            raise ValueError(
                f"not supported by browsers (the UI evaluates it): {construct}"
            )
        return value

    @model_validator(mode="after")
    def _known_groups(self) -> "TypeOptionAliasPattern":
        groups = re.compile(self.match).groups
        for ref in _TOOLTIP_GROUP.findall(self.tooltip):
            if int(ref) > groups:
                raise ValueError(
                    f"tooltip refers to {{{ref}}} but match '{self.match}' has"
                    f" only {groups} group(s)"
                )
        return self


class TypeOption(BaseModel):
    name: Annotated[
        str,
        Field(
            description=(
                "The top-level data key, or a data-loc (e.g. `#/spec/users`) for a"
                " nested value; also the key of the value in the entity's `options`"
            ),
            examples=["os", "#/spec/users"],
        ),
    ]
    title: Annotated[str, Field(examples=["Operating System"])]
    default: Annotated[
        Any | None,
        Field(
            description=(
                "The default value to use in the list if the entity has not set this"
                " option"
            )
        ),
    ] = None
    aliases: Annotated[
        dict[str, Annotated[str, Field(description="Markdown formatted string")]],
        Field(description="A key-value list of aliases to use for the options"),
    ] = {}
    alias_patterns: Annotated[
        list[TypeOptionAliasPattern],
        Field(
            description=(
                "Aliases for values matching a regular expression; used for values"
                " without an entry in `aliases`, the first matching one wins"
            )
        ),
    ] = []


class TypeLink(BaseModel):
    name: Annotated[str, Field(examples=["repo"])]
    title: Annotated[str, Field(examples=["GitLab Repository"])]
    icon: Annotated[
        str,
        Field(description="An SVG image used as button icon for this link"),
    ] = consts.SVG_LINK


class TypeLog(BaseModel):
    name: Annotated[str, Field(examples=["installation"])]
    title: Annotated[str, Field(examples=["Installation"])]
    description: Annotated[
        str,
        Field(
            description=(
                "Description of this log, shown in the UI below the title of"
                " the log details (Markdown is supported)"
            )
        ),
    ] = ""
    renderer: Annotated[
        str,
        Field(
            description=(
                "The UI renderer of this log, e.g. `messages` (default),"
                " `problem`, `progress`, `document` or `markdown` (see the VAYS"
                " docs)"
            ),
            pattern=r"^[a-z][a-z0-9_]*$",
        ),
    ] = "messages"
    options: Annotated[
        dict[str, Any],
        Field(description="Renderer-specific options (see the docs of the renderer)"),
    ] = {}


class TypeActionHook(str, enum.Enum):
    """
    Hooks are used to define on what operations an action can be (if
    `force: false`) or automatically gets (if `force: true`) triggered (for the
    specific entity type).

    The possible operations are:

      - `arbitrary` means the `POST /entity/{type}/{name}/run/{action}` endpoint
      - `create:*` means the `POST /entity/{type}` endpoint
      - `edit:*` means the `PUT` and `PATCH /entity/{type}/{name}` endpoints
      - `delete:*` means the `DELETE /entity/{type}/{name}` endpoint
    """

    ARBITRARY = "arbitrary"
    CREATE_BEFORE = "create:before"
    CREATE_AFTER = "create:after"
    EDIT_BEFORE = "edit:before"
    EDIT_AFTER = "edit:after"
    DELETE_BEFORE = "delete:before"
    DELETE_AFTER = "delete:after"


class TypeAction(BaseModel):
    name: Annotated[str, Field(examples=["install"])]
    title: Annotated[str, Field(examples=["Install"])]
    description: Annotated[str, Field(description="Markdown formatted string")] = ""
    dangerous: Annotated[
        bool,
        Field(
            description=(
                "Show confirmation dialogue in UI (with text from `description` field)"
            )
        ),
    ] = False
    icon: Annotated[
        str,
        Field(description="An SVG image used as button icon for this action"),
    ] = consts.SVG_ACTION
    perms: Annotated[
        list[Permission | str],
        Field(
            description=(
                "The list of perms on the particular entity, at least one of which is"
                " required to run this action"
            )
        ),
    ] = ["act"]
    force: Annotated[
        bool,
        Field(
            description=(
                "Run this action automatically when performing the hooked operation"
                " (otherwise it is optional; has no effect on the hook `arbitrary`; if"
                " `force` is `true`, actions perms are bypassed for all hooks except"
                " for `arbitrary`)"
            )
        ),
    ] = False
    hooks: list[TypeActionHook] = [TypeActionHook.ARBITRARY]


class TypeFavoriteOperation(str, enum.Enum):
    """
    The following standard operations exist:

    For the endpoint `POST /entity/{type}`:

      - `create_new` (if `NewEntity` is sent)
        *But this is not available here because it's global operation for a
        type and not entity-specific.*
      - `create_copy` (if `CopyEntity` is sent)
      - `create_link` (if `LinkEntity` is sent)

    For the endpoints `PUT` and `PATCH /entity/{type}/{name}`:

      - `edit`

    And for the endpoint `DELETE /entity/{type}/{name}`:

      - `delete`
    """

    # CREATE_NEW is not available as favorite
    CREATE_COPY = "create_copy"
    CREATE_LINK = "create_link"
    EDIT = "edit"
    DELETE = "delete"


class TypeFavorite(BaseModel):
    name: Annotated[
        str | TypeFavoriteOperation,
        Field(
            description="""
    Name of the action or operation
    """
        ),
    ] = "edit"
    action: Annotated[
        bool,
        Field(
            description="""
    Is it a (custom defined) action (or a standard operation)
    """
        ),
    ] = False


class Type(BaseModel):
    name: Annotated[str, Field(examples=["host"])]
    title: Annotated[str, Field(examples=["Hosts"])]
    name_pattern: Annotated[
        str,
        Field(description="Regular expression for names of entities of this type"),
    ] = consts.NAME_PATTERN
    name_example: Annotated[
        str,
        Field(description="An example for a name of an entity of this type"),
    ] = ""
    name_generated: Annotated[
        Literal["never", "optional", "enforced"],
        Field(description=consts.DESC_NAME_GENERATED),
    ] = "never"
    description: Annotated[str, Field(description="Markdown formatted string")] = ""
    create: Annotated[
        bool,
        Field(
            description=(
                "Allow creation of this type of entities (still requires the according"
                " *perms*)"
            )
        ),
    ] = True
    edit: Annotated[
        bool,
        Field(
            description=(
                "Allow editing of this type of entities (still requires the"
                " according *perms*)"
            )
        ),
    ] = True
    delete: Annotated[
        bool,
        Field(
            description=(
                "Allow deletion of this type of entities (still requires the according"
                " *perms*)"
            )
        ),
    ] = True
    favorites: Annotated[
        list[TypeFavorite],
        Field(
            description=(
                "A list of actions and operations to defined the more prominent buttons"
                " and their order in UI"
            )
        ),
    ] = []
    options: Annotated[
        list[TypeOption],
        Field(
            description=(
                "A list of data values always attached when listing entities of this"
                " type"
            )
        ),
    ] = []
    links: Annotated[
        list[TypeLink],
        Field(
            description=(
                "A list of external links (e.g. to a code repository or dashboard)"
                " rendered per entity when listing entities of this type"
            )
        ),
    ] = []
    logs: list[TypeLog] = []
    actions: list[TypeAction] = []


#
# Status
#


class Meta(BaseModel):
    version: str
    oidc_url: str
    oidc_client_ids: list[str]


class RepoStatus(BaseModel):
    available: Annotated[
        bool,
        Field(
            description=(
                "Whether the remote data repository could be reached the last"
                " time it was needed."
            )
        ),
    ]
    stale: Annotated[
        bool,
        Field(
            description=(
                "Whether reads are currently answered from the last known state"
                " because the remote is unavailable."
            )
        ),
    ]
    synced: Annotated[
        datetime | None,
        Field(description="Time of the last successful sync with the remote."),
    ]
    error: Annotated[
        str | None,
        Field(description="Why the remote is unavailable (None when it is not)."),
    ]


class Status(BaseModel):
    hash: Annotated[
        str | None,
        Field(
            description=consts.DESC_HASH
            + " None when no data is available at all (503)."
        ),
    ]
    repo: RepoStatus
