"""
Session security: inactivity expiry + CSRF protection, wired into app.py
as FastHTML Beforeware (see `security_before`).

How it works:
- Every session gets a CSRF token (`_csrf_token`) and activity timestamps
  when first seen / after connecting (app.py calls `init_session`).
- Pages render the token in a <meta name="csrf-token"> tag (MainLayout);
  the CSRF_JS snippet below attaches it to every htmx request as an
  X-CSRF-Token header and to every plain form submit as a hidden
  `_csrf_token` field, so no individual form/button needs wiring.
- `security_before` runs before every route: it enforces the inactivity
  timeout and rejects unsafe-method requests (POST/PUT/PATCH/DELETE)
  whose token is missing or wrong with 403 -- before any handler (and
  therefore any DDL) runs.
"""

import os
import secrets
import time

from starlette.responses import PlainTextResponse, RedirectResponse

# Default inactivity timeout: 30 minutes. Override with
# RSMATE_SESSION_TIMEOUT_SECONDS (0 or negative disables expiry).
SESSION_TIMEOUT_SECONDS = 30 * 60

# CSRF token length (bytes of entropy, urlsafe-encoded)
CSRF_TOKEN_LENGTH = 32

CSRF_FIELD = '_csrf_token'
CSRF_HEADER = 'x-csrf-token'
UNSAFE_METHODS = {'POST', 'PUT', 'PATCH', 'DELETE'}

# Injected into every page head (app.py hdrs). Reads the token from the
# csrf-token meta tag rendered by MainLayout.
CSRF_JS = """
(function () {
  function token() {
    var m = document.querySelector('meta[name="csrf-token"]');
    return m ? m.getAttribute('content') : '';
  }
  document.addEventListener('htmx:configRequest', function (evt) {
    evt.detail.headers['X-CSRF-Token'] = token();
  });
  document.addEventListener('submit', function (evt) {
    var form = evt.target;
    if (!form || form.method.toLowerCase() === 'get') return;
    if (form.querySelector('input[name="_csrf_token"]')) return;
    var input = document.createElement('input');
    input.type = 'hidden';
    input.name = '_csrf_token';
    input.value = token();
    form.appendChild(input);
  }, true);
})();
"""


def session_timeout_seconds() -> int:
    raw = os.getenv('RSMATE_SESSION_TIMEOUT_SECONDS', '').strip()
    if not raw:
        return SESSION_TIMEOUT_SECONDS
    try:
        return int(raw)
    except ValueError:
        return SESSION_TIMEOUT_SECONDS


def generate_csrf_token() -> str:
    """Generate a secure CSRF token."""
    return secrets.token_urlsafe(CSRF_TOKEN_LENGTH)


def init_session(session: dict) -> None:
    """(Re)initialize session security state: fresh CSRF token + timestamps.

    Called after session.clear() on the connect page and after a
    successful connect (token rotation on privilege change).
    """
    now = time.time()
    session['_session_created_at'] = now
    session['_session_last_seen_at'] = now
    session['_csrf_token'] = generate_csrf_token()


def check_session_expiry(session: dict, now: float = None) -> bool:
    """True if the session is still within the inactivity timeout.

    Sessions with no timestamp (never initialized) are treated as
    expired/invalid so callers re-initialize them.
    """
    timeout = session_timeout_seconds()
    if timeout <= 0:
        return True
    last_seen = session.get('_session_last_seen_at',
                            session.get('_session_created_at'))
    if last_seen is None:
        return False
    return (now or time.time()) - last_seen <= timeout


def touch_session(session: dict, now: float = None) -> None:
    """Record activity, sliding the inactivity window forward."""
    session['_session_last_seen_at'] = now or time.time()


def get_csrf_token(session: dict) -> str:
    """Get or create the session's CSRF token."""
    token = session.get('_csrf_token')
    if not token:
        token = generate_csrf_token()
        session['_csrf_token'] = token
    return token


def validate_csrf_token(session: dict, token) -> bool:
    """Constant-time CSRF token check. Missing token never validates."""
    expected = session.get('_csrf_token')
    if not expected or not token or not isinstance(token, str):
        return False
    return secrets.compare_digest(expected, token)


async def security_before(session, request):
    """FastHTML Beforeware: session expiry + CSRF on unsafe methods.

    Returning a response blocks the route handler from running.
    """
    # --- Session inactivity expiry (only once a session exists) ---
    if '_session_created_at' in session or 'dbinfo' in session:
        if not check_session_expiry(session):
            session.clear()
            init_session(session)
            if request.headers.get('hx-request'):
                return PlainTextResponse(
                    'Session expired. Please reconnect.', status_code=401,
                    headers={'HX-Redirect': '/'})
            return RedirectResponse('/', status_code=303)
        touch_session(session)
    else:
        init_session(session)

    # --- CSRF on state-changing requests ---
    if request.method.upper() in UNSAFE_METHODS:
        token = request.headers.get(CSRF_HEADER)
        if not token:
            try:
                form = await request.form()
                token = form.get(CSRF_FIELD)
            except Exception:
                token = None
        if not validate_csrf_token(session, token):
            return PlainTextResponse(
                'CSRF validation failed. Reload the page and try again.',
                status_code=403)
    return None
