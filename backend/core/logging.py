def mask_id(value: str | None) -> str:
    """Hide a WhatsApp ID or phone number so only the last 4 digits remain."""
    if not value:
        return "unknown"
    return "***" + value.split("@")[0].split(":")[0][-4:]
