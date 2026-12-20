# Billing dependencies
Payment authorization reads the customer ledger.
KG: service:Billing | depends_on | database:Ledger
