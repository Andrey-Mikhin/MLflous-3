import json
from app.db import get_conn

def seed_state():
    with open('domain_service/state.json') as f:
        state = json.load(f)

    conn = get_conn()
    cur = conn.cursor()

    for ident in state['identities']:
        cur.execute(
            "INSERT INTO identities (user_id, tenant_id, role) VALUES (%s, %s, %s) "
            "ON CONFLICT (user_id) DO NOTHING",
            (ident['user_id'], ident['tenant_id'], ident['role'])
        )

    for acc in state['accounts']:
        cur.execute(
            "INSERT INTO accounts (tenant_id, name, plan, region, storage_used_gib, storage_limit_gib) "
            "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (tenant_id) DO NOTHING",
            (acc['tenant_id'], acc['name'], acc['plan'], acc['region'],
             acc['storage_used_gib'], acc['storage_limit_gib'])
        )

    for svc in state['service_statuses']:
        cur.execute(
            "INSERT INTO service_statuses (service_id, region, status, incident_id, description) "
            "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (service_id, region) DO NOTHING",
            (svc['service_id'], svc['region'], svc['status'],
             svc.get('incident_id'), svc.get('description'))
        )

    for t in state.get('tickets', []):
        cur.execute(
            "INSERT INTO tickets (ticket_id, tenant_id, user_id, service_id, title, description, priority, status) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (ticket_id) DO NOTHING",
            (t['ticket_id'], t['tenant_id'], t['user_id'], t.get('service_id'),
             t.get('subject') or t.get('title') or '(no title)',
             t.get('description') or '',
             t.get('priority'),
             t.get('status', 'open'))
        )

    conn.commit()
    cur.close()
    conn.close()
    print("Seed OK")

if __name__ == '__main__':
    seed_state()
