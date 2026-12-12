"""Summarize every distinct Trivy finding for the exact release commit."""
from collections import Counter
from datetime import datetime, timezone

RANK = {'CRITICAL': 0, 'HIGH': 1, 'MEDIUM': 2, 'LOW': 3, 'UNKNOWN': 4}


def summarize(reports, sha):
    unique = {}
    raw_count = 0
    for image, report in reports.items():
        for result in report.get('Results') or []:
            for vuln in result.get('Vulnerabilities') or []:
                raw_count += 1
                severity = vuln.get('Severity', 'UNKNOWN').upper()
                row = dict(image=image, id=vuln.get('VulnerabilityID', ''),
                           severity=severity if severity in RANK else 'UNKNOWN',
                           package=vuln.get('PkgName', ''),
                           installed=vuln.get('InstalledVersion', ''),
                           fixed=vuln.get('FixedVersion', '') or '',
                           target=result.get('Target', ''))
                key = (image, row['id'], row['package'], row['installed'], result.get('Type', ''))
                previous = unique.get(key)
                if previous is None:
                    unique[key] = row
                else:
                    if RANK[row['severity']] < RANK[previous['severity']]:
                        previous['severity'] = row['severity']
                    previous['fixed'] = ', '.join(sorted(set(filter(None, (previous['fixed'] + ', ' + row['fixed']).split(', ')))))
    items = sorted(unique.values(), key=lambda row: (RANK[row['severity']], not bool(row['fixed']), row['id'], row['image']))
    return dict(sha=sha, checked_at=datetime.now(timezone.utc).isoformat(),
                raw_count=raw_count, count=len(items),
                fixable=sum(bool(row['fixed']) for row in items),
                severity=dict(Counter(row['severity'] for row in items)),
                containers=dict(Counter(row['image'] for row in items)), items=items)


