import secrets


def new_id(prefix: str) -> str:
    """Opaque, prefixed identifier, e.g. asg_3f9a1c0b7e2d4a6f."""
    return f"{prefix}_{secrets.token_hex(8)}"
