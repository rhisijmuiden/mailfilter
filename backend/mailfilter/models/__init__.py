"""ORM models. Each feature keeps its models in its own module; import them here
so Alembic sees every table."""

from .archive import ArchiveDomain, ArchiveMessage, ArchivePurge, ArchiveSeal
from .apikeys import ApiKey
from .billing import BillingCustomer, Reseller, UsageCustomerMonth, UsageDaily, UsageMonth
from .core import AppSetting, AuditLog, AuthSession, Domain, User, user_domain
from .dmarc import DmarcIngest, DmarcReport, DmarcRow
from .feedback import SpamFeedback
from .gateway import AddressRoute, CloudTenant, DestinationPolicy, OutboundHold, DomainDestination, DomainRoute, RelayNetwork, RelayPort, SmtpAccount, TlsPolicy
from .cluster import ClusterNode, ClusterNonce
from .mailtrap import MailTrap, MailTrapNetwork, mailtrap_user
from .links import LinkClick
from .lists import DigestDomain, DigestSent, SenderListEntry
from .reports import MonthlyReportUser, MonthlyStats
from .system import SystemSample
from .trace import QuarantineAction, TraceMessage, TraceRecipient

__all__ = ["ApiKey", "ArchiveDomain", "ArchiveMessage", "ArchivePurge", "ArchiveSeal", "AppSetting", "AuditLog", "AuthSession", "Domain", "User", "user_domain", "QuarantineAction", "TraceMessage", "TraceRecipient",
           "DmarcIngest", "DmarcReport", "DmarcRow",
           "AddressRoute", "CloudTenant", "DestinationPolicy", "OutboundHold", "DomainDestination", "DomainRoute", "RelayNetwork", "RelayPort", "SmtpAccount", "TlsPolicy",
           "ClusterNode", "ClusterNonce",
           "DigestDomain", "DigestSent", "SenderListEntry", "MailTrap", "MailTrapNetwork", "mailtrap_user",
           "MonthlyReportUser", "MonthlyStats", "SpamFeedback",
           "BillingCustomer", "Reseller", "UsageCustomerMonth", "UsageDaily", "UsageMonth", "LinkClick", "SystemSample"]
