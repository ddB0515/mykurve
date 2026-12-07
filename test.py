import asyncio
import os

from mykurve import MyKurveApi
from mykurve.data_classes import TimeRange

# Credentials come from environment variables so real ones never end up in this file.
userName = os.environ["MYKURVE_USERNAME"]
password = os.environ["MYKURVE_PASSWORD"]
mfaSecret = os.environ.get("MYKURVE_MFA_SECRET")  # leave unset if the account has no 2FA

async def main():
    api = MyKurveApi()

    token = await api.get_token(userName, password, mfa_secret=mfaSecret)
    print(token)

    account = await api.get_accounts(token.access_token)
    print(account)

    # account_info = await api.get_account_info(token.access_token, account.accounts[0].accountNumber)
    # print(account_info)

    dashboard = await api.get_dashboard(token.access_token, account.accounts[0].accountNumber)
    print(dashboard)
    # print(dashboard.accountNumber)

    consumption = await api.get_consumption_graph(token.access_token, account.accounts[0].accountNumber, TimeRange.DAY, 0)
    print(consumption)


if __name__ == "__main__":
    asyncio.run(main())
