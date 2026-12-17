# Deploy FROSTIQ to AWS (written, NOT yet verified on a real account)

**Cost first:** everything is usage-billed (IoT Core, Lambda, DynamoDB on-demand, SNS, SQS, Cognito, HTTP API,
CloudWatch). Free-tier eligibility depends on your account. Create an AWS Budget with an email alert
before deploying, and follow the cleanup section at the end.

Needs: AWS CLI v2, AWS SAM CLI, Python 3.13, credentials via `aws configure sso` or `aws configure`.
Never put keys in this repository.

```powershell
aws sts get-caller-identity
cd aws
sam validate --lint
sam build
sam deploy --guided --stack-name frostiq --region ap-south-1 --capabilities CAPABILITY_IAM
cd ..
```
Enter your alert email and confirm the SNS subscription email. Note the stack outputs.

```powershell
aws lambda invoke --function-name <SeedFunctionName> --region ap-south-1 seed.json
aws cognito-idp admin-create-user --user-pool-id <UserPoolId> --username admin1 --message-action SUPPRESS --region ap-south-1
aws cognito-idp admin-set-user-password --user-pool-id <UserPoolId> --username admin1 --password "<StrongPassword1>" --permanent --region ap-south-1
aws cognito-idp admin-add-user-to-group --user-pool-id <UserPoolId> --username admin1 --group-name admin --region ap-south-1
.\aws\provision_device.ps1 -DeviceId frostiq-dev-001 -PolicyName <DevicePolicyName>
pip install -r requirements-aws.txt
python scripts\publish_mqtt.py --endpoint <endpoint> --device-id frostiq-dev-001 --scenario sustained
```
Dashboard: put ApiUrl, region and UserPoolClientId into `web/config.js`, then
`python -m http.server 8080 --directory web`. To host elsewhere, redeploy with `WebOrigin` set to that origin.

## Cleanup
For each certificate: detach policy and thing, deactivate, delete; delete the thing.
Then `sam delete --stack-name frostiq`. Check leftover CloudWatch log groups and the SAM S3 bucket.
