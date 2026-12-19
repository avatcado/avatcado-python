# Security policy

Report a suspected vulnerability privately to [hello@avatcado.com](mailto:hello@avatcado.com) with “Python SDK security” in the subject. Include the affected SDK and Python versions, impact, and a minimal reproduction with dummy data. Keep security reports out of public issues until a fix is available.

The current PyPI release receives security fixes. Upgrade to the latest compatible release and use a supported Python runtime.

Keep API keys and webhook signing secrets on the server. Revoke exposed API keys promptly. If a webhook secret was exposed, disable the receiver until you have replaced the secret and updated your verification configuration. Redact raw requests, request queries, webhook headers, response bodies, customer numbers and application logs before sharing any diagnostic material.
