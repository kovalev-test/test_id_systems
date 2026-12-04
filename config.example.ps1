# Эти адреса используются для входа в браузере и отправки SOAP-запросов.
$env:UI_URL = 'http://demo.id-sys.ru/bank_client/'
$env:SOAP_URL = 'http://demo.id-sys.ru/bank_client/service/idbank_customers'
# Запрашиваем учётные данные UI и сохраняем их в окружении текущего процесса.
$uiAccount = Get-Credential -Message 'Учётная запись UI'
$env:UI_USER = $uiAccount.UserName
$env:UI_PASSWORD = $uiAccount.GetNetworkCredential().Password
# Для WS-Security используем учётную запись SOAP из задания.
$soapAccount = Get-Credential -Message 'Учётная запись SOAP'
$env:SOAP_USER = $soapAccount.UserName
$env:SOAP_PASSWORD = $soapAccount.GetNetworkCredential().Password
