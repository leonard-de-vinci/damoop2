import os
import sys

# the cloud providers page lives in providers_db/ at the root of the repo
# we add that folder to the places python looks for modules, so we can import it from here
PROVIDERS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "providers_db")
if PROVIDERS_DIR not in sys.path:
    sys.path.append(PROVIDERS_DIR)


def render():
    import providers_page
    providers_page.render()
