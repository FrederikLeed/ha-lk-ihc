"""Talk to the IHC controller without blocking Home Assistant, and without surprising the house.

The ihcsdk is synchronous and pushes notifications from a thread of its own, so everything it does
runs in an executor and every notification is handed back to the event loop before an entity sees
it.

Two rules are enforced here rather than in the platforms, so there is one place to check:

- In read-only mode no command is ever sent. Reading the installation stays fully available.
- A command is only sent for a resource that came from the project file, so a bad id cannot be
  written into an installation by mistake.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from ihcsdk.ihccontroller import IHCController

from .const import COMMAND_TIMEOUT, CONNECT_TIMEOUT, DOMAIN, HTTP_TIMEOUT
from .services import ControllerStatus, ControllerStatusReader

_LOGGER = logging.getLogger(__name__)

type ValueCallback = Callable[[Any], None]


class IHCAuthError(HomeAssistantError):
    """The controller refused the username or password."""


class IHCConnectError(HomeAssistantError):
    """The controller could not be reached, or did not answer in time."""


class IHCReadOnlyError(ServiceValidationError):
    """A command was attempted while the entry is in read-only mode.

    A validation error rather than a plain failure: nothing is broken, the integration is set up
    that way, and Home Assistant then shows the reason instead of a server error with a traceback.
    """


def apply_http_timeout(controller: IHCController, timeout: float = HTTP_TIMEOUT) -> bool:
    """Give the sdk's HTTP session a timeout, and say whether it could be set.

    ihcsdk posts to the controller with no timeout at all, so a controller that accepts a connection
    and then stops answering would hold on to a Home Assistant executor thread for as long as the
    socket stays open. Nothing above this can cut that short: a job already running in an executor
    cannot be cancelled. So the bound has to be on the request itself.
    """
    try:
        session = controller.client.connection.session
        original_post = session.post
    except AttributeError:  # a different sdk version, or a stand-in in a test
        _LOGGER.debug("Could not set an HTTP timeout on the IHC session")
        return False

    def post_with_timeout(*args: Any, **kwargs: Any) -> Any:
        kwargs.setdefault("timeout", timeout)
        return original_post(*args, **kwargs)

    session.post = post_with_timeout
    return True


def last_transport_error(controller: Any) -> Exception | None:
    """The exception the sdk swallowed on its last request, if there was one.

    The sdk's soap_action catches a transport or parse error, logs it and returns False, so a login
    that never reached the controller comes back exactly like one the controller refused. The
    connection object keeps the exception, and that is the only way to tell the two apart. When a
    Home Assistant host boots faster than the network or the controller answers, this is the
    difference between retrying setup and wrongly asking for the password.
    """
    try:
        return controller.client.connection.last_exception
    except AttributeError:  # a different sdk version, or a stand-in in a test
        return None


def watch_logins(controller: IHCController, on_login: Callable[[], None]) -> bool:
    """Call on_login after each time the sdk has had to log in again, and say whether it could.

    The sdk logs in again on its own when a request fails, as every request does while the controller
    is restarting after a power cut. It then asks for its notifications again, but never checks that
    the controller took them - and a controller that has only just started answers before it has
    loaded its project. A login again is the one sign the sdk gives that the controller went away.
    """
    try:
        original = controller.re_authenticate
    except AttributeError:  # a different sdk version
        _LOGGER.debug("Could not watch the IHC controller's logins")
        return False

    def re_authenticate(*args: Any, **kwargs: Any) -> bool:
        logged_in = original(*args, **kwargs)
        if logged_in:
            on_login()
        return logged_in

    controller.re_authenticate = re_authenticate
    return True


def read_project_revision(controller: IHCController) -> tuple[Any, Any] | None:
    """The revision of the project the controller runs, or None if it could not be read.

    It changes with every upload from IHC Visual, even of an unchanged project. Call it in an executor.
    """
    info = controller.client.get_project_info()
    if not info:
        return None
    return (info.get("projectMajorRevision"), info.get("projectMinorRevision"))


def create_controller(url: str, username: str, password: str) -> IHCController:
    """Build the sdk's controller, with its HTTP timeout. Call it in an executor.

    Nothing is sent to the controller here, but for an https address the sdk opens and reads its
    certificate file and sets up an SSL context, which is blocking I/O the event loop must not do.
    """
    controller = IHCController(url, username, password)
    apply_http_timeout(controller)
    return controller


class IHCConnection:
    """One connection to one IHC controller."""

    def __init__(self, hass: HomeAssistant, url: str, controller: IHCController) -> None:
        """Wrap a controller built by create_controller. Use async_create from async code."""
        self.hass = hass
        self.url = url
        self._controller = controller
        self._listeners: dict[int, list[ValueCallback]] = {}
        self._known_ids: set[int] = set()
        self._values: dict[int, Any] = {}
        self.info: dict[str, Any] = {}
        self.read_only = True
        self._closed = False
        self._on_restart: Callable[[], None] | None = None
        self._project_revision: tuple[Any, Any] | None = None
        watch_logins(controller, self._on_login)

    @classmethod
    async def async_create(cls, hass: HomeAssistant, url: str, username: str, password: str) -> IHCConnection:
        """Prepare a connection, building the sdk's controller in an executor. Nothing is sent yet."""
        controller = await hass.async_add_executor_job(create_controller, url, username, password)
        return cls(hass, url, controller)

    # --- connecting ---------------------------------------------------------

    async def async_connect(self) -> dict[str, Any]:
        """Authenticate and return the controller's system information.

        The timeout here bounds the wait for an executor slot; the request itself is bounded by the
        HTTP timeout set in apply_http_timeout, because a running executor job cannot be cancelled.
        """
        try:
            async with asyncio.timeout(CONNECT_TIMEOUT):
                authenticated = await self.hass.async_add_executor_job(self._controller.authenticate)
        except TimeoutError as err:
            raise IHCConnectError(f"The IHC controller at {self.url} did not answer in time") from err
        except Exception as err:  # the sdk raises whatever the transport raised
            raise IHCConnectError(f"Could not reach the IHC controller at {self.url}: {err}") from err
        if not authenticated:
            transport_error = last_transport_error(self._controller)
            if transport_error is not None:
                # The login never reached the controller. Reported as a connection problem, so
                # setup is retried - an auth error would stop retrying and ask for the password.
                raise IHCConnectError(
                    f"Could not reach the IHC controller at {self.url}: {transport_error}"
                ) from transport_error
            raise IHCAuthError("The IHC controller refused the username or password")
        self.info = await self.hass.async_add_executor_job(self._controller.client.get_system_info) or {}
        return self.info

    async def async_project(self) -> str:
        """Return the project XML, which describes the whole installation."""
        try:
            async with asyncio.timeout(CONNECT_TIMEOUT):
                project = await self.hass.async_add_executor_job(self._controller.get_project)
        except TimeoutError as err:
            raise IHCConnectError("The IHC controller did not send the project in time") from err
        if not project:
            raise IHCConnectError("The IHC controller did not return a project")
        self._project_revision = await self._async_project_revision()
        return project

    async def _async_project_revision(self) -> tuple[Any, Any] | None:
        """Read the project's revision, or None if the controller would not say."""
        try:
            return await self.hass.async_add_executor_job(read_project_revision, self._controller)
        except Exception:  # noqa: BLE001 - not knowing is not a failure, it only skips one check
            _LOGGER.debug("Could not read the IHC project's revision", exc_info=True)
            return None

    async def async_status(self) -> ControllerStatus:
        """Read what the controller says about itself, in an executor.

        Never fatal: a controller that will not answer these is still perfectly usable, and an
        installation should not fail to set up because it cannot report its own signal strength.
        """
        try:
            return await self.hass.async_add_executor_job(ControllerStatusReader(self._controller.client).read)
        except Exception:  # noqa: BLE001 - status is a nicety, the installation is not
            _LOGGER.debug("Could not read the controller's own status", exc_info=True)
            return ControllerStatus()

    # --- noticing a restart -------------------------------------------------

    # After either of these the controller's notifications cannot be trusted, and nothing in the sdk
    # says so: entities stop updating with no error anywhere, while commands keep working. Reading
    # everything again from the start is the one way back that is certain - the same thing a reload
    # by hand does, and it picks up a new project as well.

    @callback
    def async_on_restart(self, on_restart: Callable[[], None]) -> None:
        """Call on_restart, once, when the controller has restarted or loaded a new project."""
        self._on_restart = on_restart

    async def async_check_project(self) -> None:
        """Tell the entry if the controller has loaded a new project since this connection read it.

        An upload from IHC Visual re-initialises the controller for some seconds: it drops every
        notification but keeps the session, so the sdk's long poll goes on answering, empty, and the
        sdk never notices. The project's revision is the one thing that shows it happened.
        """
        if self._closed or self._on_restart is None or self._project_revision is None:
            return
        revision = await self._async_project_revision()
        if revision is not None and revision != self._project_revision:
            self._async_restarted("loaded a new project")

    def _on_login(self) -> None:
        """Hear of a new login from the sdk, on whichever thread made it."""
        self.hass.loop.call_soon_threadsafe(self._async_restarted, "needed a new login, as after a restart")

    @callback
    def _async_restarted(self, what: str) -> None:
        """Tell the entry, once and unless it is closing, that the controller should be read again."""
        if self._closed or self._on_restart is None:
            return
        on_restart, self._on_restart = self._on_restart, None
        _LOGGER.warning("The IHC controller at %s %s; reading it again", self.url, what)
        on_restart()

    async def async_close(self) -> None:
        """Stop notifications and log out."""
        self._closed = True
        self._listeners.clear()
        await self.hass.async_add_executor_job(self._controller.disconnect)

    @property
    def serial_number(self) -> str:
        """Return the controller's serial number, which identifies the config entry."""
        return str(self.info.get("serial_number") or "").strip()

    # --- reading ------------------------------------------------------------

    def register(self, ihc_ids: list[int]) -> None:
        """Record which resources exist, so a command can only go to one of them."""
        self._known_ids.update(ihc_ids)

    async def async_subscribe(self, ihc_id: int, value_callback: ValueCallback) -> None:
        """Call value_callback whenever the controller reports a new value for this resource.

        The first value arrives the same way, because the sdk asks for the current value when the
        notification is enabled, so entities start with the real state of the house.
        """
        self._listeners.setdefault(ihc_id, []).append(value_callback)
        if len(self._listeners[ihc_id]) == 1:
            await self.hass.async_add_executor_job(
                self._controller.add_notify_event, ihc_id, self._on_notification, True
            )
        elif ihc_id in self._values:
            value_callback(self._values[ihc_id])

    def _on_notification(self, ihc_id: int, value: Any) -> None:
        """Handle a value from the sdk's notify thread. Runs outside the event loop."""
        self.hass.loop.call_soon_threadsafe(self._dispatch, ihc_id, value)

    @callback
    def _dispatch(self, ihc_id: int, value: Any) -> None:
        """Hand a new value to the entities that asked for it."""
        self._values[ihc_id] = value
        for value_callback in self._listeners.get(ihc_id, []):
            try:
                value_callback(value)
            except Exception:  # one bad entity must not stop the others
                _LOGGER.exception("Error handling IHC value for resource %s", ihc_id)

    def value(self, ihc_id: int) -> Any | None:
        """Return the last value seen for a resource."""
        return self._values.get(ihc_id)

    # --- writing ------------------------------------------------------------

    async def async_set_bool(self, ihc_id: int, value: bool) -> None:
        """Switch a resource on or off."""
        await self._async_command(self._controller.set_runtime_value_bool, ihc_id, value)

    async def async_set_int(self, ihc_id: int, value: int) -> None:
        """Set a whole number on a resource, such as a light level."""
        await self._async_command(self._controller.set_runtime_value_int, ihc_id, value)

    async def async_set_float(self, ihc_id: int, value: float) -> None:
        """Set a decimal number on a resource."""
        await self._async_command(self._controller.set_runtime_value_float, ihc_id, value)

    async def async_set_timer(self, ihc_id: int, milliseconds: int) -> None:
        """Set a timer resource, such as a function block's own timer."""
        await self._async_command(self._controller.set_runtime_value_timer, ihc_id, milliseconds)

    async def async_set_time(self, ihc_id: int, hours: int, minutes: int, seconds: int) -> None:
        """Set a time-of-day resource."""
        await self._async_command(self._controller.set_runtime_value_time, ihc_id, hours, minutes, seconds)

    async def async_pulse(self, ihc_id: int) -> None:
        """Send a short on and off, the way a wall switch does."""
        await self.async_set_bool(ihc_id, True)
        await asyncio.sleep(0.1)
        await self.async_set_bool(ihc_id, False)

    async def _async_command(self, method: Callable[..., bool], ihc_id: int, *values: Any) -> None:
        """Send one command, after the two safety checks. Most take one value; a time takes three."""
        if self.read_only:
            raise IHCReadOnlyError(translation_domain=DOMAIN, translation_key="read_only")
        if ihc_id not in self._known_ids:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="unknown_resource",
                translation_placeholders={"resource": str(ihc_id)},
            )
        try:
            async with asyncio.timeout(COMMAND_TIMEOUT):
                sent = await self.hass.async_add_executor_job(method, ihc_id, *values)
        except TimeoutError as err:
            raise IHCConnectError(f"The IHC controller did not accept the command for {ihc_id} in time") from err
        if not sent:
            raise IHCConnectError(f"The IHC controller rejected the command for resource {ihc_id}")
