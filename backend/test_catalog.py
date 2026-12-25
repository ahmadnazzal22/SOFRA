import requests
response = requests.post('http://localhost:8001/auth/login', json={'phone': '+962790073201', 'password': 'testpassword123'})
token = response.json()['access_token']
headers = {'Authorization': f'Bearer {token}', 'Content-Type': 'application/json'}

# Test catalog search directly
response = requests.get('http://localhost:8001/catalog/search', params={'q': 'منسف', 'latitude': 32.08, 'longitude': 36.10, 'limit': 5}, headers=headers)
print('Catalog search status:', response.status_code)
data = response.json()
print('Results count:', len(data.get('results', [])))
for item in data.get('results', [])[:3]:
    name = item.get('item_name')
    price = item.get('price')
    currency = item.get('currency')
    branch = item.get('branch_name')
    print(f'  - {name}: {price} {currency} at {branch}')