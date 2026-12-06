#!/usr/bin/env python3
"""Create a local Keycloak realm and random test credentials; print no secrets."""
import json
from pathlib import Path
import secrets

HERE = Path(__file__).resolve().parent
state = HERE / '.state'
state.mkdir(mode=0o700, exist_ok=True)
secret_file = state / 'secrets.json'
if secret_file.exists():
    credentials = json.loads(secret_file.read_text())
else:
    credentials = {name: secrets.token_urlsafe(24) for name in ('admin', 'alice', 'bob')}
secret_file.write_text(json.dumps(credentials))
secret_file.chmod(0o600)
env = state / 'keycloak.env'
env.write_text('KC_BOOTSTRAP_ADMIN_USERNAME=demo-admin\nKC_BOOTSTRAP_ADMIN_PASSWORD=' + credentials['admin'] + '\n')
env.chmod(0o600)
def client(name, audience):
    return {'clientId': name, 'enabled': True, 'protocol': 'openid-connect', 'publicClient': True,
            'standardFlowEnabled': True, 'implicitFlowEnabled': False,
            'directAccessGrantsEnabled': False, 'serviceAccountsEnabled': False,
            'redirectUris': ['http://127.0.0.1:18881/callback'],
            'webOrigins': ['http://127.0.0.1:18881'],
            'attributes': {'pkce.code.challenge.method': 'S256'},
            'defaultClientScopes': [], 'optionalClientScopes': ['ai.invoke'],
            'protocolMappers': [{'name': 'api-audience', 'protocol': 'openid-connect',
               'protocolMapper': 'oidc-audience-mapper', 'config': {'included.custom.audience': audience,
                 'access.token.claim': 'true', 'id.token.claim': 'false'}},
               {'name': 'subject', 'protocol': 'openid-connect', 'protocolMapper': 'oidc-sub-mapper',
                'config': {'access.token.claim': 'true', 'introspection.token.claim': 'true'}}]}
realm = {'realm': 'walmart', 'enabled': True, 'sslRequired': 'none',
         'registrationAllowed': False, 'resetPasswordAllowed': False,
         'accessTokenLifespan': 300,
         'clientScopes': [{'name': 'ai.invoke', 'protocol': 'openid-connect',
            'attributes': {'include.in.token.scope': 'true', 'display.on.consent.screen': 'true'}}],
         'clients': [client('walmart-cli', 'walmart-ai'), client('wrong-audience-cli', 'other-api')],
         'users': [{'id': uid, 'username': user, 'firstName': user.capitalize(), 'lastName': 'Demo',
             'email': user + '@example.invalid', 'emailVerified': True, 'enabled': True,
             'requiredActions': [], 'credentials': [{'type': 'password', 'value': credentials[user], 'temporary': False}]}
            for user, uid in [('alice', '11111111-1111-4111-8111-111111111111'), ('bob', '22222222-2222-4222-8222-222222222222')]]}
imports = state / 'import'
imports.mkdir(mode=0o755, exist_ok=True)
(imports / 'walmart-realm.json').write_text(json.dumps(realm, indent=2))
print('Initialized local realm walmart. Credentials are in .state/secrets.json (not printed).')
