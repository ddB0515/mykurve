from typing import List, Optional
from datetime import datetime
from dataclasses import dataclass, fields
from enum import Enum


def from_dict(cls, data: dict):
    """Build dataclass `cls` from an API response, ignoring fields it doesn't define.

    Kurve can add new fields at any time; passing them straight to the dataclass
    would raise TypeError and break the call.
    """
    known = {field.name for field in fields(cls)}
    return cls(**{key: value for key, value in data.items() if key in known})

class TimeRange(Enum):
    DAY = 'Day'
    WEEK = 'Week'
    MONTH = 'Month'
    YEAR = 'Year'

@dataclass
class Token:
    access_token: str
    expires_in: int
    token_type: str
    scope: str
    CRC32: bool
    mfaEnabled: bool
    mfaRequiredInDays: None

@dataclass
class Account:
    accountNumber: str
    isActive: bool
    hasDebt: bool
    hasInactiveDebt: bool
    propertyAddress: str
    consumptionType: str
    utility: str
    utilityType: str

@dataclass
class Accounts:
    accounts: List[Account]

@dataclass
class AccountInfo:
    firstName: str
    lastName: str
    initials: str
    emailAddress: str
    phoneNumbers: List[str]
    fullAddress: str
    suburb: None
    postcode: str
    moveInDate: datetime
    moveOutDate: Optional[datetime]
    utility: str
    utilityType: str
    supplier: str
    accountNumber: int
    linkedAccounts: List[str]
    additionalInformation: str
    tariffStandingCharge: float
    tariffRate: float
    emergencyCreditAllowance: float

# Define the Tariff class
@dataclass
class Tariff:
    tariffId: int
    consumerNumber: str
    pricingPlanCode: str
    pricingPlanDescription: str
    rate: float
    standingCharge: float
    tariffChangeDate: datetime

# Define the TariffHistory class
@dataclass
class TariffHistory:
    tariffs: List[Tariff]
    tariffInForceNow: Tariff

@dataclass
class PagedMeterReading:
    periodStartUtc: datetime
    readTimeUtc: datetime
    actualValue: float
    consumptionValue: float
    consumptionCost: float
    standingCharge: float


@dataclass
class ConsumptionMeter:
    meterSerial: str
    totalPagedConsumptionValue: float
    totalPagedConsumptionCost: float
    pagedMeterReadings: List[PagedMeterReading]
    meterUnit: str
    rateCharge: float
    standingCharge: float


@dataclass
class ConsumptionAverages:
    dailyCost: Optional[float]
    dailyUsage: Optional[float]
    weeklyCost: Optional[float]
    weeklyUsage: Optional[float]
    monthlyCost: Optional[float]
    monthlyUsage: Optional[float]

# Define the Dashboard class
@dataclass
class Dashboard:
    customerNumber: str
    accountNumber: str
    primaryConsumerNumber: str
    firstName: str
    lastName: str
    initials: str
    email: str
    creditThreshold: float
    lastKnownVelocityBalance: float
    lastKnownVelocityBalanceDate: datetime
    lastPayAmount: float
    consumptionBalance: float
    combinedBalance: float
    emergencyCreditAllowance: float
    emergencyCreditIsActive: bool
    isEmergencyCreditAvailable: bool
    emergencyCreditActivationDate: Optional[datetime]
    emergencyCreditConsumptionBalanace: float
    emergencyCreditRemaining: float
    lastMeterReadingDate: datetime
    lastMeterReading: float
    todaysUsage: float
    todaysUsageCost: float
    valveStatus: str
    payPointNumber: str
    inHouseDisplaySerialNumber: Optional[str]
    agedDebtAmount: Optional[float]
    agedDebtAmountDateTime: datetime
    paymentPlan: str
    paymentPlanActivationDate: Optional[datetime]
    amountPaid: Optional[float]
    tariffHistory: TariffHistory
    utility: str
    utilityType: str

@dataclass
class ConsumptionGraph:
    consumptionMeter: ConsumptionMeter
    tariffHistory: TariffHistory
    consumptionAverages: ConsumptionAverages
