import streamlit as st

import providers_page

# standalone version: python3 -m streamlit run providers_app.py
# inside damoop, the same page is shown by views/cloud_providers.py
st.set_page_config(page_title="Cloud providers database", layout="wide")
st.title("Cloud providers database (DaMoOp WP2)")
providers_page.render()
