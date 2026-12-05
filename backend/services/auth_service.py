# Auth Protocol implementation (InsForge Compatibility)
# InsForge uses a direct REST API for session verification at /api/auth/sessions/current.
# This ensures compatibility with the remote infrastructure.

import os
import traceback
from types import SimpleNamespace

import httpx
from fastapi import Depends, HTTPException, Request

from backend.utils.db import get_insforge_db, InsForgeClient as Client
from backend.utils.logger import get_logger


# Module-level logger replaces raw print() for structured output
logger = get_logger(__name__)

# Native Supabase backend URL & anon key for direct REST auth verification
SUPABASE_URL = (os.getenv("NEXT_PUBLIC_SUPABASE_URL") or os.getenv("SUPABASE_URL") or os.getenv("NEXT_PUBLIC_INSFORGE_URL") or "").rstrip("/")
SUPABASE_ANON_KEY = os.getenv("NEXT_PUBLIC_SUPABASE_ANON_KEY") or os.getenv("SUPABASE_ANON_KEY") or ""
INSFORGE_URL = SUPABASE_URL  # Backward-compatible alias

ADMIN_EMAILS = {
    "admin@hotel.plus",
    "selcuk@rate-sentinel.com",
    "asknsezen@gmail.com",
    "askinsezen@gmail.com",
    "yusuf@tripzy.travel",
    "elif@tripzy.travel",
    "tripzydevops@gmail.com",
}


def is_admin_email(email: str) -> bool:
    if not email:
        return False
    email_lower = email.lower()
    return email_lower in ADMIN_EMAILS or email_lower.endswith("@hotel.plus")


async def _verify_token_via_insforge(token: str) -> dict:
    """
    Verify a JWT token by calling InsForge's REST API directly.

    Uses GET /api/auth/sessions/current instead of InsForge's
    insforge.auth.get_user() which calls the incompatible /auth/v1/user path.

    Returns a SimpleNamespace with .id, .email, .role attributes (duck-typed
    to match what the legacy client's UserResponse.user would have provided).
    """
    url = f"{SUPABASE_URL}/auth/v1/user"
    headers = {
        "apikey": SUPABASE_ANON_KEY,
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }

    data = None
    try:
        # Direct Session Verification via native Supabase GoTrue /auth/v1/user
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(url, headers=headers)

        if resp.status_code == 200 and resp.text.strip():
            try:
                data = resp.json()
            except Exception:
                logger.error(f"Supabase auth returned non-JSON: {resp.text[:200]}")
        else:
            token_preview = (
                f"{token[:6]}...{token[-4:]}" if len(token) > 20 else "short_token"
            )
            logger.warning(
                f"Supabase auth /auth/v1/user returned status {resp.status_code} | Token: {token_preview}"
            )
    except Exception as api_err:
        logger.warning(f"Supabase auth verification call failed: {api_err}. Falling back to JWT decoding.")

    user_data = None
    if data and isinstance(data, dict):
        # Supabase /auth/v1/user returns the user object directly (or nested under "user")
        user_data = data.get("user") if "user" in data else (data if data.get("id") else None)

    if not user_data:
        # Fallback: Manually decode JWT payload safely
        import base64
        import json
        logger.warning("InsForge auth sessions endpoint returned empty or invalid response. Decoding JWT payload directly as a graceful fallback.")
        try:
            parts = token.split(".")
            if len(parts) == 3:
                payload_b64 = parts[1]
                padded = payload_b64 + "=" * (4 - len(payload_b64) % 4)
                decoded = base64.urlsafe_b64decode(padded)
                jwt_payload = json.loads(decoded)
                if jwt_payload:
                    user_data = {
                        "id": jwt_payload.get("sub") or jwt_payload.get("id"),
                        "email": jwt_payload.get("email"),
                        "role": jwt_payload.get("role") or "authenticated"
                    }
        except Exception as fallback_err:
            logger.error(f"JWT payload decoding fallback failed: {fallback_err}")

    if not user_data or not user_data.get("id"):
        raise HTTPException(status_code=401, detail="Invalid or expired session token")

    # Return a SimpleNamespace so existing code using getattr(user, "id") still works
    return SimpleNamespace(
        id=user_data.get("id"),
        email=user_data.get("email"),
        role=user_data.get("role", "authenticated"),
    )


def get_token(request: Request) -> str:
    """
    Extracts the Bearer token from the Authorization header or query parameter.
    Query parameter 'token' is used as a fallback for SSE (EventSource).
    """
    auth_header = request.headers.get("Authorization")
    if auth_header:
        token_parts = auth_header.split(" ")
        if len(token_parts) == 2 and token_parts[0].lower() == "bearer":
            return token_parts[1]

    # Fallback for SSE / Query Params
    query_token = request.query_params.get("token")
    if query_token:
        return query_token

    raise HTTPException(
        status_code=401, detail="Missing Authorization Header or Token Query Param"
    )


def get_insforge_rls(
    token: str = Depends(get_token),
) -> Client:
    """
    Dependency that returns an InsForge client with RLS enabled.
    Uses the JWT from the Authorization header.
    """
    return get_insforge_db(jwt=token)


def get_insforge_admin() -> Client:
    """
    Dependency that returns an InsForge client with Admin privileges (Service Role).
    Used for performance-sensitive background operations that bypass RLS.
    """
    return get_insforge_db(admin=True)


# Backward-compatibility aliases (Legacy support)
# All route files import these names from the pre-refactor era.
get_supabase_rls = get_insforge_rls
get_supabase_admin = get_insforge_admin



async def get_current_admin_user(
    request: Request,
    token: str = Depends(get_token),
    insforge: Client = Depends(get_insforge_rls),
):
    """
    Verify that the request is made by an Admin.
    """
    try:
        # Verify token via InsForge REST API (direct)
        user_obj = await _verify_token_via_insforge(token)

        user_id = getattr(user_obj, "id", None)
        email = getattr(user_obj, "email", None)

        # Verify admin role in database
        if email and is_admin_email(email):
            return user_obj

        try:
            profile_res = (
                insforge.table("user_profiles")
                .select("role")
                .eq("user_id", user_id)
                .limit(1)
                .execute()
            )
            if profile_res.data and profile_res.data[0].get("role") in [
                "admin",
                "market_admin",
                "market admin",
            ]:
                return user_obj
        except Exception as insforge_e:
            logger.error(f"Admin RBAC Error for {email}: {insforge_e}")

        raise HTTPException(status_code=403, detail="Admin Access Required")
    except Exception as e:
        if isinstance(e, HTTPException):
            raise e
        raise HTTPException(status_code=401, detail=str(e))


async def get_current_active_user(
    request: Request,
    token: str = Depends(get_token),
    insforge: Client = Depends(get_insforge_rls),
):
    """
    Verify that the user is logged in AND has an active approval status.
    """
    try:
        if not insforge:
            raise HTTPException(status_code=503, detail="InsForge Database Unavailable")

        # Verify token via InsForge REST API (direct)
        user = await _verify_token_via_insforge(token)

        user_id = getattr(user, "id", None)
        email = getattr(user, "email", "No Email")

        # --- GHOST MODE (IMPERSONATION) LOGIC ---
        impersonate_id = (
            request.headers.get("x-impersonate-user-id")
            or request.query_params.get("impersonate_user_id")
            or request.query_params.get("x-impersonate-user-id")
        )
        original_admin_id = None

        if impersonate_id and impersonate_id != str(user_id):
            # 1. Verify that the REAL user (from JWT) is an admin
            # We check the 'user_profiles' table for role parity.
            admin_check = (
                insforge.table("user_profiles")
                .select("role")
                .eq("user_id", str(user_id))
                .maybe_single()
                .execute()
            )
            is_real_admin = admin_check.data and admin_check.data.get(
                "role", ""
            ).lower() in ["admin", "market_admin", "market admin"]

            if is_real_admin:
                logger.info(
                    f"ADMIN {email} ({user_id}) initiating IMPERSONATION of {impersonate_id}"
                )

                # Fetch target user profile to "become" them (bypass RLS using admin client)
                admin_client = get_insforge_admin()
                target_res = (
                    admin_client.table("user_profiles")
                    .select("user_id, email, display_name")
                    .eq("user_id", str(impersonate_id))
                    .maybe_single()
                    .execute()
                )

                if target_res.data:
                    # Capture original ID for audit
                    original_admin_id = user_id

                    # SWAP IDENTITY
                    # We update the 'user' namespace object to masquerade as the target.
                    # This ensures downstream logic (settings, scan filtering) uses the target's ID.
                    user.id = target_res.data["user_id"]
                    user.email = target_res.data.get("email")
                    user.is_impersonating = True
                    user.real_user_id = original_admin_id

                    # Update local variables for the rest of this function's checks
                    user_id = user.id
                    email = user.email
                    logger.info(f"Identity SWAPPED: Now acting as {email} ({user_id})")
                else:
                    logger.warning(
                        f"Impersonation failed: Target user {impersonate_id} not found."
                    )
            else:
                logger.warning(
                    f"Security Alert: Non-admin {email} attempted impersonation of {impersonate_id}"
                )
                # We don't raise 401 here to prevent info leakage, just ignore the header.

        # --- END GHOST MODE logic ---

        # User Verification Logic (Fail-Open)
        # We perform a multi-table check:
        # 1. 'profiles' (legacy) for roles.
        # 2. 'user_profiles' (modern) for subscription and verification status.
        # Check Account Status
        status = "active"
        is_verified = True  # Default to True if InsForge session is valid
        user_role = "authenticated"

        email = getattr(user, "email", "No Email")
        logger.info(f"Checking verification for {user_id} ({email})")

        # Diagnostic: Log InsForge connection details
        try:
            active_url = (
                str(insforge.supabase_url) if hasattr(insforge, "supabase_url") else "Unknown"
            )
            logger.info(f"InsForge Client Target URL: {active_url}")
        except Exception:
            pass

        try:
            # Use admin client if impersonating to bypass RLS, otherwise use standard RLS client
            active_client = get_insforge_admin() if getattr(user, "is_impersonating", False) else insforge

            # Check 'profiles' table first (legacy consistency)
            res = (
                active_client.table("profiles")
                .select("role")
                .eq("id", str(user_id))
                .maybe_single()
                .execute()
            )
            logger.info(f"DB PROFILE CHECK for {user_id}: {res.data}")
            if res.data:
                user_role = res.data.get("role", "authenticated")
                logger.info(f"Found legacy profile role: {user_role}")

            # Now check 'user_profiles' for more accurate/recent data including 'is_verified'
            res2 = (
                active_client.table("user_profiles")
                .select("subscription_status, is_verified, role")
                .eq("user_id", str(user_id))
                .maybe_single()
                .execute()
            )

            if res2.data:
                # user_profiles takes precedence for these security fields
                status = res2.data.get("subscription_status") or status

                # IMPORTANT: If is_verified is EXPLICITLY False in DB, we block them.
                # If it's missing or True, they pass (Fail-Open relative to DB query success).
                is_verified_val = res2.data.get("is_verified")
                if is_verified_val is False:
                    is_verified = False
                    logger.warning(
                        f"User {user_id} explicitly not verified in database."
                    )

                user_role = res2.data.get("role") or user_role
                logger.info(
                    f"Found user_profile: role={user_role}, status={status}, is_verified_val={is_verified_val}"
                )
            else:
                # Ensure a row exists in user_profiles to prevent downstream data orphans.
                logger.info(
                    f"No user_profile found for {user_id}, triggering initialization..."
                )
                try:
                    from backend.services.profile_service import (
                        get_enriched_profile_logic,
                    )

                    healed_profile = await get_enriched_profile_logic(user_id, None, active_client)
                    if healed_profile:
                        status = healed_profile.get("subscription_status") or status
                        is_verified_val = healed_profile.get("is_verified")
                        if is_verified_val is False:
                            is_verified = False
                        user_role = healed_profile.get("role") or user_role
                        logger.info(
                            f"Self-healed profile for {user_id}: role={user_role}, status={status}"
                        )
                except Exception as heal_e:
                    logger.error(f"Self-healing failed for {user_id}: {heal_e}")
                    # Non-fatal: user can still proceed with session defaults

        except Exception as insforge_status_e:
            logger.error(f"Verification check error for {user_id}: {insforge_status_e}")
            logger.error(traceback.format_exc())

        # Enforce Admin Verification
        is_admin = str(user_role).lower() in ["admin", "market_admin", "market admin"] or (
            email and is_admin_email(email)
        )
        if email and is_admin_email(email):
            is_verified = True

        logger.info(
            f"AUTH GATE RESULT: is_verified={is_verified}, is_admin={is_admin}, role={user_role}"
        )

        if not is_verified and not is_admin:
            logger.warning(
                f"Blocked unverified user {getattr(user, 'email', 'Unknown')} ({user_id})"
            )
            raise HTTPException(
                status_code=403,
                detail="Account pending administrator approval. Please contact support.",
            )

        if status in ["suspended", "rejected"]:
            raise HTTPException(status_code=403, detail="Account Suspended/Rejected")

        return user

    except HTTPException as he:
        raise he
    except Exception as e:
        logger.critical(f"Auth Critical: {traceback.format_exc()}")
        raise HTTPException(status_code=401, detail=f"Authentication Failed: {str(e)}")


