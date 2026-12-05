"""Bank transfer and OPay: your account details and the rules for paying by transfer.

HOW TO USE THIS FILE
--------------------
1. Change the five account details in part 1 to your own.
2. Restart the server.

The rest of the file is plain Python: variables, lists, dictionaries and if/else.
Nothing here talks to the database, so you can read it from top to bottom.
"""

# ---------------------------------------------------------------------------
# 1. Your account details. Change these five lines to your own.
#    Keep the quotation marks. The numbers are text, so write them as text.
# ---------------------------------------------------------------------------

BANK_NAME = "Zenith Bank"            # the bank you use
BANK_ACCOUNT_NAME = "Zhaevora"       # the name on your bank account
BANK_ACCOUNT_NUMBER = "0000000000"   # your account number (10 digits)

OPAY_ACCOUNT_NAME = "Zhaevora"       # the name on your OPay account
OPAY_NUMBER = "08000000000"          # the OPay number customers transfer to

# The example details above are not real accounts. While they are still here the
# checkout tells the customer so. "details_are_examples" below does that check.
EXAMPLE_NUMBERS = ["0000000000", "08000000000"]


# ---------------------------------------------------------------------------
# 2. The ways a customer can pay.
#    Each line is a pair: (the code saved with the order, the name the customer sees).
# ---------------------------------------------------------------------------

PAYMENT_CHOICES = [
    ("pay_on_delivery", "Pay on delivery"),
    ("bank_transfer", "Bank transfer"),
    ("opay", "OPay transfer"),
]

# The two ways that need the customer to send money first.
TRANSFER_METHODS = ["bank_transfer", "opay"]


# ---------------------------------------------------------------------------
# 3. What the customer is shown when they choose a transfer.
# ---------------------------------------------------------------------------

def is_transfer(payment_method):
    """True when this payment method needs a transfer."""
    return payment_method in TRANSFER_METHODS


def transfer_details(payment_method):
    """Return what the customer needs to know to make the transfer.

    Returns None for pay on delivery, because no transfer is needed.
    """
    if payment_method == "bank_transfer":
        return {
            "title": "Pay by bank transfer",
            "account": [
                {"label": "Bank", "value": BANK_NAME},
                {"label": "Account name", "value": BANK_ACCOUNT_NAME},
                {"label": "Account number", "value": BANK_ACCOUNT_NUMBER},
            ],
            "steps": [
                "Open your banking app and choose Transfer.",
                "Send the exact amount shown above to this account.",
                "Write your phone number as the reference.",
                "Fill in your bank details below, then place the order.",
            ],
        }

    if payment_method == "opay":
        return {
            "title": "Pay with OPay",
            "account": [
                {"label": "OPay account name", "value": OPAY_ACCOUNT_NAME},
                {"label": "OPay number", "value": OPAY_NUMBER},
            ],
            "steps": [
                "Open your OPay app and choose Transfer.",
                "Choose to send to an OPay user and enter the OPay number above.",
                "Send the exact amount shown above and write your phone number as the reference.",
                "Fill in your bank details below, then place the order.",
            ],
        }

    return None


def details_are_examples():
    """True while the account numbers in part 1 are still the example ones."""
    if BANK_ACCOUNT_NUMBER in EXAMPLE_NUMBERS:
        return True
    if OPAY_NUMBER in EXAMPLE_NUMBERS:
        return True
    return False


def payment_payload():
    """Everything the checkout page needs to know about paying."""
    methods = []
    for code, label in PAYMENT_CHOICES:
        methods.append({"code": code, "label": label})

    transfer = {}
    for code in TRANSFER_METHODS:
        transfer[code] = transfer_details(code)

    return {
        "methods": methods,
        "transfer": transfer,
        "details_are_examples": details_are_examples(),
    }


# ---------------------------------------------------------------------------
# 4. Checking the bank details the customer types in.
# ---------------------------------------------------------------------------

def account_number_is_valid(account_number):
    """True when the account number has 10 digits (11 for an OPay wallet)."""
    digits = account_number.replace(" ", "")
    # isdigit() alone also accepts full-width, Arabic-Indic and superscript digits, which no
    # bank account uses, so the digits must be the ordinary 0 to 9 as well.
    return digits.isascii() and digits.isdigit() and len(digits) in (10, 11)


def check_sender_details(payment_method, sender_bank, sender_name, sender_account):
    """Return the mistakes in the bank details the customer typed.

    The result is a dictionary. It is empty when everything is fine.
    """
    errors = {}

    if not is_transfer(payment_method):
        return errors  # pay on delivery needs no bank details

    if not sender_bank:
        errors["sender_bank"] = ["Enter the bank or wallet you paid from."]
    if not sender_name:
        errors["sender_name"] = ["Enter the account name you paid from."]
    if not account_number_is_valid(sender_account):
        errors["sender_account"] = ["Enter a 10-digit account number (11 digits for an OPay wallet)."]

    return errors
