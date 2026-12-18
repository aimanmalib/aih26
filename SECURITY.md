# Security policy

Vouch decides whether invoices get paid, so a way to make it pay something it should not is a security bug.

## Reporting a vulnerability

Please report privately through GitHub: open the repository's **Security** tab and choose
[**Report a vulnerability**](https://github.com/aimanmalib/aih26/security/advisories/new). Do not open a public issue for it. If that form is not available, open an issue titled "Security contact" with no
details, and the maintainer will reply with a private channel.

Useful in a report:

- what you sent (an invoice text, an API request, a configuration) and what Vouch did with it;
- which decision went wrong — a payment that should have been held, a rule the checker missed, a prompt injection inside
  invoice text that changed what an agent did, or a key or secret exposed;
- the run ID from the trace if you used the demo page.

You can expect an acknowledgement within 7 days. Fixes come with a regression scenario or test that fails without them.

## Scope

- In scope: this repository's code and the demo at `https://vouch.sasateguh.com/`.
- Out of scope: the model providers and their APIs, denial of service by sending volume, and findings that need a key you
  were not given.

The demo uses invented suppliers, GSTINs and bank accounts; there is no real payment rail behind it.
