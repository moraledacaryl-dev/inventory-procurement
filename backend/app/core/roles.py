from enum import StrEnum


class Role(StrEnum):
    OWNER = "owner"
    INVENTORY_MANAGER = "inventory_manager"
    PROCUREMENT_OFFICER = "procurement_officer"
    RECEIVER = "receiver"
    COUNTER = "counter"
    VIEWER = "viewer"


ROLE_PERMISSIONS = {
    Role.OWNER: {"*"},
    Role.INVENTORY_MANAGER: {
        "stock.request", "recipes.read", "prep.record", "inventory.*", "items.*", "locations.*", "counts.*", "reports.read",
        "procurement.read", "suppliers.read", "receiving.read",
    },
    Role.PROCUREMENT_OFFICER: {
        "procurement.*", "suppliers.*", "receiving.read", "reports.read",
        "recipes.read", "inventory.read", "items.read", "locations.read",
    },
    Role.RECEIVER: {
        "stock.request", "receiving.*", "recipes.read", "inventory.read", "procurement.read",
        "items.read", "locations.read", "suppliers.read",
    },
    Role.COUNTER: {
        "stock.request", "counts.create", "counts.submit", "counts.read", "recipes.read", "prep.record",
    },
    Role.VIEWER: {"*.read"},
}


def permissions_for_role(role: str) -> list[str]:
    try:
        return sorted(ROLE_PERMISSIONS.get(Role(role), set()))
    except ValueError:
        return []


def has_permission(role: str, permission: str) -> bool:
    permissions = set(permissions_for_role(role))
    if "*" in permissions or permission in permissions:
        return True
    domain = permission.split(".", 1)[0]
    return f"{domain}.*" in permissions or "*.read" in permissions and permission.endswith(".read")


def accessible_modules(role: str) -> list[str]:
    modules = {
        "dashboard": "inventory.read",
        "stock-requests": "stock.request",
        "items": "items.read",
        "locations": "locations.read",
        "stock": "inventory.read",
        "inventory-operations": "inventory.read",
        "counts": "counts.read",
        "suppliers": "suppliers.read",
        "purchasing": "procurement.read",
        "receiving": "receiving.read",
        "production": "inventory.read",
        "recipe-library": "recipes.read",
        "reports": "reports.read",
        "integrations": "reports.read",
        "readiness": "reports.read",
        "rollout": "reports.read",
        "users": "users.*",
    }
    return [module for module, permission in modules.items() if has_permission(role, permission)]
