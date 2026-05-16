def csv_to_beancount(csv_path: str, account_name: str, currency: str = "USD") -> str:
    """Convert a bank CSV file to Beancount journal entries.

    Args:
        csv_path: Path to the CSV file on local filesystem or S3.
        account_name: Target Beancount account (e.g. Assets:Bank:Checking).
        currency: Commodity/currency symbol.

    Returns:
        Beancount journal entry string.

    Raises:
        NotImplementedError: Stub for Phase 2.
    """
    raise NotImplementedError("Phase 2 — implement CSV parsing and Beancount entry generation")
