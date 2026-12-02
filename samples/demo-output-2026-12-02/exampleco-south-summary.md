# Vendor risk summary: exampleco-south

Overall rating: high risk

Met: 5. Partial: 2. Missing: 1.

Each missing requirement counts as 2 and each partial requirement counts as 1. The total here is 4. A total of 0 is low risk, a total of 1 or 2 is medium risk, and a total of 3 or more is high risk.

## Results

- MFA-1: met. Needs review: false. Citation: multi-factor-authentication.md: Multi-factor authentication
- ENC-1: met. Needs review: false. Citation: encryption.md: Encryption at rest and in transit
- IR-1: partial. Needs review: true. Citation: incident-notice.md: Customer notice
- BKP-1: partial. Needs review: true. Citation: backups.md: Backups
- SUB-1: missing. Needs review: true. Citation: none
- ACC-1: met. Needs review: false. Citation: access-review.md: Access review
- VUL-1: met. Needs review: false. Citation: vulnerabilities.md: Vulnerability management
- DEL-1: met. Needs review: false. Citation: data-deletion.md: Data deletion

## Gaps

### IR-1 (partial)

Requirement: Customers receive notice of a security incident within a stated time.

Rationale: The excerpt states that customers receive notice of a security incident after an internal review and that the note names what happened. It does not state any time frame for the notice, which the requirement calls for.

Citation: incident-notice.md: Customer notice

### BKP-1 (partial)

Requirement: Customer data is backed up and restore testing is performed on those backups.

Rationale: The excerpt states that customer data is backed up every week and that copies are stored in a second place. It does not mention any restore testing of those backups.

Citation: backups.md: Backups

### SUB-1 (missing)

Requirement: A list of subprocessors is kept and customers are notified before a change to that list of subprocessors.

Rationale: The vendor documents do not cover this requirement.

Citation: none

## Follow-up questions

1. Which part of this requirement is not in the documents you sent? Customers receive notice of a security incident within a stated time.
2. Which part of this requirement is not in the documents you sent? Customer data is backed up and restore testing is performed on those backups.
3. How do you meet this requirement, and which document describes it? A list of subprocessors is kept and customers are notified before a change to that list of subprocessors.
