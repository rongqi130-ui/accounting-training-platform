param([string]$JavaHome = "", [switch]$Install, [switch]$Recovery)
$ErrorActionPreference = 'Stop'
$Root = Join-Path $PSScriptRoot '.local-state/kafka'
$Dist = 'kafka_2.13-4.1.2'
$Kafka = Join-Path $Root $Dist
$Python = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $Python)) {
    $Python = Join-Path $PSScriptRoot '../accounting-training-platform/.venv/Scripts/python.exe'
}
function Invoke-KafkaJava {
    & $Java @args
    if ($LASTEXITCODE) { throw "Java failed ($LASTEXITCODE)" }
}
if (-not $JavaHome) {
    $JavaHome = Join-Path $env:USERPROFILE '.jdks/openjdk-17.0.2'
    if (-not (Test-Path -LiteralPath $JavaHome)) { $JavaHome = $env:JAVA_HOME }
}
if (-not $JavaHome) { throw 'Set -JavaHome to JDK 17 or 21.' }
$Java = Join-Path $JavaHome 'bin/java.exe'
if (-not (Test-Path -LiteralPath $Java)) { throw 'Set -JavaHome to JDK 17 or 21.' }
New-Item -ItemType Directory -Force -Path $Root | Out-Null
if ($Install) {
    $Archive = Join-Path $Root "$Dist.tgz"
    $Hash = '78AC6E488B1071122F9608DFDB363F6FE50E1DBBC492347002C0398DFBF77E0D8CAA5BF794C5937379721004DFE92025937D238B0FAF4EB715529417FD43B491'
    if (-not (Test-Path -LiteralPath $Archive)) {
        $Temp = "$Archive.part"
        try {
            Invoke-WebRequest -UseBasicParsing -Uri "https://downloads.apache.org/kafka/4.1.2/$Dist.tgz" -OutFile $Temp
        } catch {
            Invoke-WebRequest -UseBasicParsing -Uri "https://archive.apache.org/dist/kafka/4.1.2/$Dist.tgz" -OutFile $Temp
        }
        if ((Get-FileHash -LiteralPath $Temp -Algorithm SHA512).Hash -ne $Hash) { throw 'Kafka checksum mismatch.' }
        Move-Item -LiteralPath $Temp -Destination $Archive
    }
    if ((Get-FileHash -LiteralPath $Archive -Algorithm SHA512).Hash -ne $Hash) { throw 'Kafka checksum mismatch.' }
    & tar.exe -xzf $Archive -C $Root
    if ($LASTEXITCODE) { throw 'Kafka extraction failed.' }
    & $Python -m pip install -r (Join-Path $PSScriptRoot 'requirements-kafka.txt')
    if ($LASTEXITCODE) { throw 'Kafka Python client installation failed.' }
}
$Lib = Join-Path $Kafka 'libs/*'
if (-not (Test-Path -LiteralPath (Join-Path $Kafka 'libs'))) { throw 'Run .\start-kafka.ps1 -Install once.' }
$Data = (Join-Path $Root 'data').Replace('\','/')
$Config = Join-Path $Root 'server.properties'
if ($Recovery) {
    $Data = (Join-Path $Root 'recovery-31829').Replace('\','/')
    $Config = Join-Path $Root 'recovery-31829.properties'
    if (-not (Test-Path -LiteralPath "$Data/meta.properties") -or
        -not (Test-Path -LiteralPath "$Data/__cluster_metadata-0/00000000000000000000.log")) {
        throw 'Verified recovery copy missing. Refusing to format.'
    }
}
@"
process.roles=broker,controller
node.id=1
controller.quorum.bootstrap.servers=127.0.0.1:9093
listeners=PLAINTEXT://127.0.0.1:9092,CONTROLLER://127.0.0.1:9093
advertised.listeners=PLAINTEXT://127.0.0.1:9092
controller.listener.names=CONTROLLER
inter.broker.listener.name=PLAINTEXT
listener.security.protocol.map=CONTROLLER:PLAINTEXT,PLAINTEXT:PLAINTEXT
log.dirs=$Data
num.partitions=1
offsets.topic.replication.factor=1
transaction.state.log.replication.factor=1
transaction.state.log.min.isr=1
group.initial.rebalance.delay.ms=0
auto.create.topics.enable=false
"@ | Set-Content -LiteralPath $Config -Encoding ascii
if (-not (Test-Path -LiteralPath "$Data/meta.properties")) {
    if ((Test-Path -LiteralPath $Data) -and (Get-ChildItem -LiteralPath $Data -Force)) {
        throw 'Existing Kafka data without meta.properties. Refusing to format.'
    }
    $Id = [Convert]::ToBase64String([guid]::NewGuid().ToByteArray()).TrimEnd('=').Replace('+','-').Replace('/','_')
    Invoke-KafkaJava -cp $Lib kafka.tools.StorageTool format --standalone -t $Id -c $Config
}
Invoke-KafkaJava -Xms256m -Xmx768m -cp $Lib kafka.Kafka $Config
