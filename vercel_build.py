"""Runs on Vercel before a new version goes live: update the database tables.

If the update fails, Vercel stops and the old version stays online.
"""
import os
import subprocess
import sys

if os.environ.get('VERCEL_ENV') != 'production':
    print('Not the live site: the database is not changed.')
elif not os.environ.get('DATABASE_URL'):
    sys.exit('DATABASE_URL is missing in the Vercel project settings.')
else:
    subprocess.run([sys.executable, 'manage.py', 'migrate', '--noinput'], check=True)
