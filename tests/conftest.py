import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.pop("STORAGE_ACCOUNT_NAME", None)
os.environ.pop("APPLICATIONINSIGHTS_CONNECTION_STRING", None)
