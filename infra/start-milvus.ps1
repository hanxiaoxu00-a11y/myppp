$ErrorActionPreference = 'Stop'
$config = Join-Path $PSScriptRoot 'embedEtcd.yaml'
docker run -d --name myppp-milvus --pull never -p 127.0.0.1:42094:19530 `
  -e ETCD_USE_EMBED=true -e ETCD_DATA_DIR=/var/lib/milvus/etcd `
  -e ETCD_CONFIG_PATH=/milvus/configs/embedEtcd.yaml `
  -e COMMON_STORAGETYPE=local -e DEPLOY_MODE=STANDALONE `
  --mount "type=bind,src=$config,dst=/milvus/configs/embedEtcd.yaml,readonly" `
  --mount type=volume,src=myppp-milvus-data,dst=/var/lib/milvus `
  --health-cmd 'curl -f http://localhost:9091/healthz' --health-interval 15s `
  milvusdb/milvus:v2.6.9 milvus run standalone
if ($LASTEXITCODE -ne 0) { throw 'Milvus startup failed' }
