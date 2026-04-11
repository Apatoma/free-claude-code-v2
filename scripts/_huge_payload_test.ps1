$huge = 'x' * 200000
$tool = @{
  name='giant_tool'
  description=$huge
  input_schema=@{
    type='object'
    description=$huge
    properties=@{
      cmd=@{ type='string'; description=$huge }
    }
  }
}
$payload = @{
  model='claude-sonnet-4-20250514'
  max_tokens=80
  stream=$false
  system=$huge
  tools=@($tool)
  messages=@(@{ role='user'; content='hola con payload enorme' })
} | ConvertTo-Json -Depth 10
try {
  $resp = Invoke-WebRequest -Uri 'http://127.0.0.1:8082/v1/messages' -Method POST -ContentType 'application/json' -Body $payload -TimeoutSec 90
  Write-Output 'HUGE_REQUEST_OK'
  Write-Output $resp.StatusCode
} catch {
  Write-Output 'HUGE_REQUEST_ERR'
  Write-Output $_.Exception.Message
  if ($_.ErrorDetails.Message) { Write-Output $_.ErrorDetails.Message }
}
