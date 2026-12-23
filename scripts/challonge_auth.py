"""Give the bot access to a Challonge bracket.

1. python scripts/challonge_auth.py          prints the link to open
2. Log in to Challonge as the account that created the bracket, open the link, click Authorize
3. python scripts/challonge_auth.py <code>   with the code from the page Challonge sends you to
   (the address ends in ?code=...; pasting the whole address works too)
"""
import asyncio
import os
import sys
from urllib.parse import urlencode, urlparse, parse_qs

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))
from utils import challonge_link

if len(sys.argv) < 2:
    print("https://api.challonge.com/oauth/authorize?" + urlencode({
        "client_id": os.environ.get("CHALLONGE_CLIENT_ID", ""), "redirect_uri": challonge_link.redirect_uri(),
        "response_type": "code", "scope": challonge_link.SCOPES}))
    sys.exit()
code = sys.argv[1]
if "code=" in code:
    code = parse_qs(urlparse(code).query)["code"][0]
token = asyncio.run(challonge_link.save_code(code))
print("Saved. Access:", token.get("scope"))
