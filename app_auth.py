def is_authorized_developer(user: object, allowed_email: object) -> bool:
    if getattr(user, "is_logged_in", False) is not True:
        return False
    if getattr(user, "email_verified", False) is not True:
        return False

    user_email = getattr(user, "email", None)
    if not isinstance(user_email, str) or not isinstance(allowed_email, str):
        return False

    return bool(allowed_email.strip()) and (
        user_email.strip().casefold() == allowed_email.strip().casefold()
    )
