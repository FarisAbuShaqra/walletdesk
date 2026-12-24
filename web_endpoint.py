"""Fixed loopback endpoint shared by the server and profile launcher."""
HOST = '127.0.0.1'
PORT = 3004
ORIGIN = f'http://{HOST}:{PORT}'
ALLOWED_HOSTS = frozenset((f'{HOST}:{PORT}', f'localhost:{PORT}'))
