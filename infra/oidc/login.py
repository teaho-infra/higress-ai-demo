#!/usr/bin/env python3
"""Local fixture login using actual Authorization Code + S256 PKCE (no password grant).
The HTML form automation is for this disposable Keycloak realm only.
"""
import argparse
import base64
import hashlib
from html.parser import HTMLParser
import http.cookiejar
import json
import os
from pathlib import Path
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

HERE = Path(__file__).resolve().parent
ISSUER = 'http://127.0.0.1:18880/realms/walmart'
CALLBACK = 'http://127.0.0.1:18881/callback'

def b64(data):
    return base64.urlsafe_b64encode(data).decode().rstrip('=')

def unb64(value):
    return base64.urlsafe_b64decode(value + '=' * (-len(value) % 4))

class Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if newurl.startswith(CALLBACK + '?'):
            return None
        if urllib.parse.urlsplit(newurl).netloc != urllib.parse.urlsplit(ISSUER).netloc:
            raise ValueError('Unexpected login redirect origin')
        return super().redirect_request(req, fp, code, msg, headers, newurl)

class LoginForm(HTMLParser):
    action = None
    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'form' and attrs.get('id') == 'kc-form-login':
            self.action = attrs['action']

class LoopbackCookiePolicy(http.cookiejar.DefaultCookiePolicy):
    # Keycloak treats loopback HTTP as a secure browser context. Match that
    # behavior only for our fixed local fixture; never relax remote transport.
    def return_ok_secure(self, cookie, request):
        if request.host == '127.0.0.1:18880' and request.type == 'http':
            return True
        return super().return_ok_secure(cookie, request)

def opener():
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), Redirects(),
        urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar(policy=LoopbackCookiePolicy())))

def fetch(op, url, fields=None):
    if urllib.parse.urlsplit(url).netloc != urllib.parse.urlsplit(ISSUER).netloc:
        raise ValueError('Unexpected endpoint origin')
    data = None if fields is None else urllib.parse.urlencode(fields).encode()
    with op.open(urllib.request.Request(url, data=data), timeout=20) as response:
        return response.read()

def discovery(op):
    doc = json.loads(fetch(op, ISSUER + '/.well-known/openid-configuration'))
    if doc['issuer'] != ISSUER:
        raise ValueError('Discovery issuer mismatch')
    return doc

def verified_id_claims(op, metadata, tokens, client, nonce):
    head, body, signature = tokens['id_token'].split('.')
    header = json.loads(unb64(head))
    if header.get('alg') != 'RS256':
        raise ValueError('Unexpected ID token algorithm')
    keys = json.loads(fetch(op, metadata['jwks_uri']))['keys']
    key = next(k for k in keys if k['kid'] == header['kid'] and k['kty'] == 'RSA')
    public = rsa.RSAPublicNumbers(int.from_bytes(unb64(key['e']), 'big'), int.from_bytes(unb64(key['n']), 'big')).public_key()
    public.verify(unb64(signature), (head+'.'+body).encode(), padding.PKCS1v15(), hashes.SHA256())
    claims = json.loads(unb64(body))
    audiences = claims['aud'] if isinstance(claims['aud'], list) else [claims['aud']]
    if claims['iss'] != ISSUER or client not in audiences or claims.get('nonce') != nonce:
        raise ValueError('ID token issuer/audience/nonce mismatch')
    if len(audiences)>1 and claims.get('azp') != client:
        raise ValueError('ID token authorized-party mismatch')
    if claims['exp'] <= time.time() or claims['iat'] > time.time()+30:
        raise ValueError('ID token lifetime invalid')
    if claims.get('at_hash') and claims['at_hash'] != b64(hashlib.sha256(tokens['access_token'].encode()).digest()[:16]):
        raise ValueError('Access token hash mismatch')
    return claims

def login(user, client='walmart-cli', scope='openid ai.invoke', bad_verifier=False):
    if user not in ('alice', 'bob'):
        raise ValueError('Only local fixture users are supported')
    op = opener(); metadata = discovery(op)
    verifier, state, nonce = secrets.token_urlsafe(48), secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    query = urllib.parse.urlencode({'client_id':client,'redirect_uri':CALLBACK,'response_type':'code',
        'scope':scope,'state':state,'nonce':nonce,'code_challenge':b64(hashlib.sha256(verifier.encode()).digest()),'code_challenge_method':'S256'})
    form = LoginForm(); form.feed(fetch(op, metadata['authorization_endpoint']+'?'+query).decode())
    if not form.action:
        raise RuntimeError('Expected Keycloak login form')
    password = json.loads((HERE/'.state/secrets.json').read_text())[user]
    try:
        fetch(op, form.action, {'username':user, 'password':password, 'credentialId':''})
    except urllib.error.HTTPError as error:
        if error.code != 302:
            raise RuntimeError('Login failed with HTTP '+str(error.code)) from None
        location = error.headers['Location']
        if not location.startswith(CALLBACK+'?'):
            raise ValueError('Unexpected callback')
    else:
        raise RuntimeError('Login did not produce authorization code')
    callback = urllib.parse.parse_qs(urllib.parse.urlsplit(location).query)
    if callback.get('state') != [state] or callback.get('iss') not in (None, [ISSUER]):
        raise ValueError('Authorization response state/issuer mismatch')
    fields = {'grant_type':'authorization_code','code':callback['code'][0],'client_id':client,
        'redirect_uri':CALLBACK,'code_verifier':secrets.token_urlsafe(48) if bad_verifier else verifier}
    try:
        tokens = json.loads(fetch(op, metadata['token_endpoint'], fields))
    except urllib.error.HTTPError as error:
        if bad_verifier and error.code == 400:
            return None
        raise RuntimeError('Code exchange failed with HTTP '+str(error.code)) from None
    if bad_verifier:
        raise AssertionError('Bad PKCE verifier was accepted')
    verified_id_claims(op, metadata, tokens, client, nonce)
    return tokens

def refresh(token):
    op = opener(); metadata=discovery(op)
    return json.loads(fetch(op, metadata['token_endpoint'],
        {'grant_type':'refresh_token','client_id':'walmart-cli','refresh_token':token}))

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--user', choices=['alice','bob'], required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = login(args.user)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with os.fdopen(os.open(args.output, os.O_WRONLY|os.O_CREAT|os.O_TRUNC, 0o600), 'w') as handle:
        json.dump(result,handle)
    args.output.chmod(0o600)
    print('Authorization Code + S256 PKCE succeeded; tokens saved to '+str(args.output)+' (not printed).')
