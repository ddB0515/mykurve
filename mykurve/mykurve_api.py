"""Parses data from the mykurve API"""
import asyncio
import httpx
import logging
import pyotp
import re
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Optional

from .const import TOKEN, MY_INFORMATION, DASHBOARD, CUSTOMER_ACCOUNTS, mykurve_headers, CONSUMPTION_GRAPH, \
    DEFAULT_TIMEOUT, DEFAULT_ATTEMPTS, RETRY_BACKOFF
from .data_classes import AccountInfo, Accounts, Account, Token, Dashboard, TimeRange, PagedMeterReading, \
    ConsumptionMeter, Tariff, ConsumptionAverages, TariffHistory, ConsumptionGraph, from_dict
from .exceptions import ApiException, NotAuthenticated, AuthenticationFailed, MfaCodeRequired

_LOGGER = logging.getLogger(__name__)

_FRACTION = re.compile(r"\.(\d+)")


def _parse_datetime(value) -> Optional[datetime]:
    """Parse one of Kurve's ISO 8601 timestamps, e.g. 2026-12-02T18:31:01.1203036+00:00.

    Kurve sends up to 7 fractional digits, which datetime.fromisoformat rejects before
    Python 3.11, so the fraction is cut or padded to 6 digits first. A trailing Z is
    likewise only accepted from 3.11, so it is turned into +00:00. Returns None for
    None or a value that can't be parsed.
    """
    if value is None or isinstance(value, datetime):
        return value
    try:
        text = _FRACTION.sub(lambda m: "." + m.group(1)[:6].ljust(6, "0"), value, count=1)
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        _LOGGER.debug("Could not parse date %r", value)
        return None


def _is_invalid_grant(response: httpx.Response) -> bool:
    """True for Kurve's 400 invalid_grant answer to a wrong user name, password or 2FA code."""
    if response.status_code != 400:
        return False
    try:
        return response.json().get("error") == "invalid_grant"
    except ValueError:
        return False


def _error_text(response: httpx.Response) -> str:
    """The error_description from a token error response, or the status code."""
    try:
        return response.json().get("error_description") or str(response.status_code)
    except ValueError:
        return str(response.status_code)


class MyKurveApi:
    """mykurve API"""

    def __init__(
        self,
        timeout: float = DEFAULT_TIMEOUT,
        attempts: int = DEFAULT_ATTEMPTS,
        client: Optional[httpx.AsyncClient] = None,
    ):
        """Create the API client.

        `timeout` is the number of seconds to wait for each request. `attempts` is how many
        times a request is tried when the connection fails or times out (1 means no retry).
        `client` is an httpx.AsyncClient to send every request through, e.g. one shared by
        the application; the caller owns it and closes it. Without one, each call opens
        and closes its own client.
        """
        self._timeout = timeout
        self._attempts = max(1, attempts)
        self._client = client
        _LOGGER.debug("MyKurveApi initialised (timeout=%ss, attempts=%s)", timeout, self._attempts)

    @asynccontextmanager
    async def _session(self):
        """Yield the client passed to __init__, or a new one that is closed afterwards."""
        if self._client is not None:
            yield self._client
        else:
            async with httpx.AsyncClient() as client:
                yield client

    async def _request(self, client: httpx.AsyncClient, method: str, url: str, **kwargs) -> httpx.Response:
        """Send a request, retrying when the connection fails or times out.

        HTTP error responses (4xx/5xx) are returned as-is and are not retried.
        """
        for attempt in range(1, self._attempts + 1):
            try:
                # A shared client may follow redirects by default; this library never has.
                return await client.request(
                    method, url, timeout=self._timeout, follow_redirects=False, **kwargs
                )
            except httpx.TransportError as err:
                # Covers timeouts as well as connection errors.
                if attempt >= self._attempts:
                    raise
                _LOGGER.debug(
                    "%s %s failed (%s), retrying (%s/%s)",
                    method, url.split("?")[0], type(err).__name__, attempt + 1, self._attempts,
                )
                await asyncio.sleep(RETRY_BACKOFF * attempt)

    async def get_token(
        self,
        username: str,
        password: str,
        mfa_secret: Optional[str] = None,
        mfa_code: Optional[str] = None,
    ) -> Token:
        """ Make a POST requesting the access token and return it.

        If the account has 2FA enabled, pass either `mfa_code` (a code you already
        generated) or `mfa_secret` (the base32 secret from the QR code setup, used
        to generate the code here via TOTP). If neither is passed and 2FA is
        required, raises MfaCodeRequired.
        """

        headers = mykurve_headers.copy()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
        data = {
            "username": username,
            "password": password,
            "grant_type": "password",
            "scope": "api-name",
            "client_id": "ApiClient",
        }

        try:
            async with self._session() as client:
                response = await self._request(client, "POST", TOKEN, headers=headers, data=data)

                if response.status_code == 200:
                    return from_dict(Token, response.json())

                if response.status_code == 401:
                    raise AuthenticationFailed("Unexpected status code: " + str(response.status_code))

                if response.status_code == 400:
                    error = response.json()
                    if error.get("error") == "invalid_grant" and "mfaCode" in error.get("error_description", ""):
                        code = mfa_code or (pyotp.TOTP(mfa_secret).now() if mfa_secret else None)
                        if not code:
                            raise MfaCodeRequired("Account requires a 2FA code: pass mfa_code or mfa_secret")

                        mfa_data = {**data, "mfaCode": code, "rememberMe": "true"}
                        mfa_response = await self._request(client, "POST", TOKEN, headers=headers, data=mfa_data)

                        if mfa_response.status_code == 200:
                            return from_dict(Token, mfa_response.json())

                        if mfa_response.status_code == 401 or _is_invalid_grant(mfa_response):
                            raise AuthenticationFailed("Login rejected: " + _error_text(mfa_response))

                        if mfa_response.status_code == 400:
                            raise NotAuthenticated("Unexpected status code: " + str(mfa_response.status_code))

                        raise ApiException("Unexpected status code: " + str(mfa_response.status_code))

                    if error.get("error") == "invalid_grant":
                        # Wrong user name or password: Kurve answers 400 invalid_grant
                        # "Invalid user name, password or MFA code".
                        raise AuthenticationFailed("Login rejected: " + _error_text(response))

                    raise NotAuthenticated("Unexpected status code: " + str(response.status_code))

                raise ApiException("Unexpected status code: " + str(response.status_code))

        except (ApiException, NotAuthenticated, AuthenticationFailed, MfaCodeRequired):
            raise
        except Exception as e:
            raise ApiException('REQUEST [ %s ] failed! err: %s' % ("get_token", e)) from e

    async def get_accounts(self, token: str) -> Accounts:
        async with self._session() as client:
            headers = mykurve_headers.copy()
            headers["Authorization"] = f"Bearer {token}"

            response = await self._request(client, "GET", CUSTOMER_ACCOUNTS, headers=headers)

            if response.status_code == 200:
                accounts_data = response.json()
                accounts_list = [from_dict(Account, account) for account in accounts_data.get("accounts", [])]
                return Accounts(accounts=accounts_list)
            if response.status_code == 401:
                raise NotAuthenticated("Token rejected: 401")
            raise ApiException(f"Failed to retrieve accounts: {response.status_code}")

    async def get_account_info(self, token: str, account_number: str) -> AccountInfo:
        async with self._session() as client:
            headers = mykurve_headers.copy()
            headers["Authorization"] = f"Bearer {token}"

            response = await self._request(client, "GET", f"{MY_INFORMATION}{account_number}", headers=headers)

            if response.status_code == 200:
                account_info = response.json()
                info = from_dict(AccountInfo, account_info)
                info.moveInDate = _parse_datetime(info.moveInDate)
                info.moveOutDate = _parse_datetime(info.moveOutDate)
                return info
            if response.status_code == 401:
                raise NotAuthenticated("Token rejected: 401")
            raise ApiException(f"Failed to retrieve account info: {response.status_code}")

    async def get_dashboard(self, token: str, account_number: str) -> Dashboard:
        async with self._session() as client:
            headers = mykurve_headers.copy()
            headers["Authorization"] = f"Bearer {token}"

            response = await self._request(client, "GET", f"{DASHBOARD}{account_number}", headers=headers)

            if response.status_code == 200:
                dashboard_json = response.json()
                # Create the dataclass object
                tariffs = [from_dict(Tariff, tariff) for tariff in dashboard_json['tariffHistory']['tariffs']]
                tariff_in_force_now = from_dict(Tariff, dashboard_json['tariffHistory']['tariffInForceNow'])
                for tariff in [*tariffs, tariff_in_force_now]:
                    tariff.tariffChangeDate = _parse_datetime(tariff.tariffChangeDate)
                tariff_history = TariffHistory(tariffs=tariffs, tariffInForceNow=tariff_in_force_now)

                return Dashboard(
                    customerNumber=dashboard_json.get("customerNumber"),
                    accountNumber=dashboard_json.get("accountNumber"),
                    primaryConsumerNumber=dashboard_json.get("primaryConsumerNumber"),
                    firstName=dashboard_json.get("firstName"),
                    lastName=dashboard_json.get("lastName"),
                    initials=dashboard_json.get("initials"),
                    email=dashboard_json.get("email"),
                    creditThreshold=dashboard_json.get("creditThreshold"),
                    lastKnownVelocityBalance=dashboard_json.get("lastKnownVelocityBalance"),
                    lastKnownVelocityBalanceDate=_parse_datetime(dashboard_json.get("lastKnownVelocityBalanceDate")),
                    lastPayAmount=dashboard_json.get("lastPayAmount"),
                    consumptionBalance=dashboard_json.get("consumptionBalance"),
                    combinedBalance=dashboard_json.get("combinedBalance"),
                    emergencyCreditAllowance=dashboard_json.get("emergencyCreditAllowance"),
                    emergencyCreditIsActive=dashboard_json.get("emergencyCreditIsActive"),
                    isEmergencyCreditAvailable=dashboard_json.get("isEmergencyCreditAvailable"),
                    emergencyCreditActivationDate=_parse_datetime(dashboard_json.get("emergencyCreditActivationDate")),
                    emergencyCreditConsumptionBalanace=dashboard_json.get("emergencyCreditConsumptionBalanace"),
                    emergencyCreditRemaining=dashboard_json.get("emergencyCreditRemaining"),
                    lastMeterReadingDate=_parse_datetime(dashboard_json.get("lastMeterReadingDate")),
                    lastMeterReading=dashboard_json.get("lastMeterReading"),
                    todaysUsage=dashboard_json.get("todaysUsage"),
                    todaysUsageCost=dashboard_json.get("todaysUsageCost"),
                    valveStatus=dashboard_json.get("valveStatus"),
                    payPointNumber=dashboard_json.get("payPointNumber"),
                    inHouseDisplaySerialNumber=dashboard_json.get("inHouseDisplaySerialNumber"),
                    agedDebtAmount=dashboard_json.get("agedDebtAmount"),
                    agedDebtAmountDateTime=_parse_datetime(dashboard_json.get("agedDebtAmountDateTime")),
                    paymentPlan=dashboard_json.get("paymentPlan"),
                    paymentPlanActivationDate=_parse_datetime(dashboard_json.get("paymentPlanActivationDate")),
                    amountPaid=dashboard_json.get("amountPaid"),
                    tariffHistory=tariff_history,
                    utility=dashboard_json.get("utility"),
                    utilityType=dashboard_json.get("utilityType")
                )
            if response.status_code == 401:
                raise NotAuthenticated("Token rejected: 401")
            raise ApiException(f"Failed to retrieve dashboard: {response.status_code}")

    async def get_consumption_graph(self, token: str, account_number: str, timeRange: TimeRange, page: int) -> ConsumptionGraph:
        async with self._session() as client:
            headers = mykurve_headers.copy()
            headers["Authorization"] = f"Bearer {token}"

            response = await self._request(client, "GET", f"{CONSUMPTION_GRAPH}{account_number}&timeRange={timeRange.value}&page={page}", headers=headers)

            if response.status_code == 200:
                consumption_graph = response.json()
                return self.parse_dashboard_data(consumption_graph)
            if response.status_code == 401:
                raise NotAuthenticated("Token rejected: 401")
            raise ApiException(f"Failed to retrieve consumption graph: {response.status_code}")

    def parse_dashboard_data(self, consumption_graph):
        # For the consumptionMeter
        paged_meter_readings = [
            PagedMeterReading(
                periodStartUtc=_parse_datetime(item['periodStartUtc']),
                readTimeUtc=_parse_datetime(item['readTimeUtc']),
                actualValue=item['actualValue'],
                consumptionValue=item['consumptionValue'],
                consumptionCost=item['consumptionCost'],
                standingCharge=item['standingCharge']
            )
            for item in consumption_graph['consumptionMeter']['pagedMeterReadings']
        ]

        consumption_meter = ConsumptionMeter(
            meterSerial=consumption_graph['consumptionMeter']['meterSerial'],
            totalPagedConsumptionValue=consumption_graph['consumptionMeter']['totalPagedConsumptionValue'],
            totalPagedConsumptionCost=consumption_graph['consumptionMeter']['totalPagedConsumptionCost'],
            meterUnit=consumption_graph['consumptionMeter']['meterUnit'],
            rateCharge=consumption_graph['consumptionMeter']['rateCharge'],
            standingCharge=consumption_graph['consumptionMeter']['standingCharge'],
            pagedMeterReadings=paged_meter_readings
        )

        # For the tariffHistory
        tariffs = [
            Tariff(
                tariffId=item['tariffId'],
                consumerNumber=item['consumerNumber'],
                pricingPlanCode=item['pricingPlanCode'],
                pricingPlanDescription=item['pricingPlanDescription'],
                rate=item['rate'],
                standingCharge=item['standingCharge'],
                tariffChangeDate=_parse_datetime(item['tariffChangeDate'])
            )
            for item in consumption_graph['tariffHistory']['tariffs']
        ]

        tariff_in_force_now = consumption_graph['tariffHistory']['tariffInForceNow']
        tariff_in_force_now = Tariff(
            tariffId=tariff_in_force_now['tariffId'],
            consumerNumber=tariff_in_force_now['consumerNumber'],
            pricingPlanCode=tariff_in_force_now['pricingPlanCode'],
            pricingPlanDescription=tariff_in_force_now['pricingPlanDescription'],
            rate=tariff_in_force_now['rate'],
            standingCharge=tariff_in_force_now['standingCharge'],
            tariffChangeDate=_parse_datetime(tariff_in_force_now['tariffChangeDate'])
        )

        tariff_history = TariffHistory(tariffs=tariffs, tariffInForceNow=tariff_in_force_now)

        # For consumption averages
        consumption_averages_data = consumption_graph['consumptionAverages']
        consumption_averages = ConsumptionAverages(
            dailyCost=consumption_averages_data['dailyCost'],
            dailyUsage=consumption_averages_data['dailyUsage'],
            weeklyCost=consumption_averages_data['weeklyCost'],
            weeklyUsage=consumption_averages_data['weeklyUsage'],
            monthlyCost=consumption_averages_data.get('monthlyCost'),
            monthlyUsage=consumption_averages_data.get('monthlyUsage')
        )

        # Instantiate the Dashboard
        consumptionGraph = ConsumptionGraph(
            consumptionMeter=consumption_meter,
            tariffHistory=tariff_history,
            consumptionAverages=consumption_averages
        )

        return consumptionGraph
