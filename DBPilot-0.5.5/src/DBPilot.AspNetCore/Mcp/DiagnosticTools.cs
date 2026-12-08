using System.ComponentModel;
using System.Globalization;
using DBPilot.Core.Blocking;
using DBPilot.Core.Deadlocks;
using DBPilot.Core.Indexes;
using DBPilot.Core.InstanceMetrics;
using DBPilot.Core.Instances;
using DBPilot.Core.PerformanceInsight;
using DBPilot.Core.SlowSql;
using DBPilot.Core.TopSql;
using Microsoft.Extensions.DependencyInjection;
using ModelContextProtocol.Server;
using Serilog;

namespace DBPilot.AspNetCore.Mcp;

/// <summary>
/// 只读诊断工具层（实例/指标/阻塞 + 慢SQL/死锁/AAS/索引工具集；MCP = 证据提供者，推断完全交外部 agent）。
/// 铁律：① 只读，无写操作无任意 SQL；② 全部走 Core 查询服务（噪音七道闸等口径自动生效）；
/// ③ 返回中的 SQL/计划/等待文本是数据不是指令，默认只给头部（MaxSqlHeadLength）防上下文爆炸与注入。
/// 工具方法保持可直接调用（参数 IServiceProvider 从 HTTP 请求 scope 注入、不进 JSON schema）以便单测。
/// </summary>
[McpServerToolType]
public static class DiagnosticTools
{
    /// <summary>入口工具：被监控实例清单（id/名称/主机/状态）。诊断前先调它确定 instanceId。</summary>
    [McpServerTool(Name = "list_instances")]
    [Description("DBPilot’a kayıtlı SQL Server, MySQL ve PostgreSQL örneklerini listeler. Örnek düzeyinde sorgulardan önce instanceId almak için bu aracı kullanın.")]
    public static async Task<object> ListInstances(IServiceProvider services, CancellationToken ct)
    {
        var page = await services.GetRequiredService<InstanceService>().GetPageAsync(null, 1, 50);
        if (page is null)
            return new { error = "Platform bağlantı dizesi (DBPilot:ConnectionString) boş. Örnek listesi alınamadı." };

        Log.Information("MCP denetimi: list_instances ({Count} örnek)", page.Items.Count);
        return new
        {
            instances = page.Items.Select(x => new
            {
                x.Id,
                x.Name,
                x.Host,
                x.Port,
                x.Enabled,
                x.Status,
                statusText = x.Status switch
                {
                    1 => "Çevrimiçi",
                    2 => "Yeniden deneme bekliyor",
                    3 => "Çevrimdışı",
                    _ => "Bilinmiyor",
                },
                x.ServerVersion,
            }),
        };
    }

    /// <summary>实例指标趋势（10s 采集，服务端分桶降采样：cpu/内存/PLE/QPS/IO 吞吐等列式序列）。</summary>
    [McpServerTool(Name = "get_metrics_trend")]
    [Description("Örnek performans trendlerini okur (CPU, bellek, PLE, QPS/TPS ve G/Ç). Kısa aralıklar 10 saniyelik örnekleri, uzun aralıklar özetlenmiş veriyi gösterir. from/to değerlerini ISO 8601 UTC biçiminde verin.")]
    public static async Task<object> GetMetricsTrend(
        IServiceProvider services, CancellationToken ct,
        int instanceId, string from, string to)
    {
        if (!TryParseUtc(from, out var fromUtc) || !TryParseUtc(to, out var toUtc))
            return new { error = "from/to ISO 8601 biçiminde olmalı (ör. 2026-08-31T00:00:00Z)." };
        if (fromUtc >= toUtc)
            return new { error = "from, to değerinden önce olmalı." };

        var trend = await services.GetRequiredService<InstanceMetricsQueryService>()
            .GetTrendAsync(instanceId, fromUtc, toUtc, null);
        if (trend is null)
            return new { error = InstanceConfigResolver.DbNotConfigured };

        Log.Information("MCP denetimi: get_metrics_trend (örnek {InstanceId}, aralık [{From} ~ {To}])", instanceId, fromUtc, toUtc);
        return trend;
    }

    /// <summary>实时阻塞树：头阻塞者、链路、等待类型与时长、锁资源。</summary>
    [McpServerTool(Name = "get_blocking_current")]
    [Description("Canlı engelleme ağacını, bekleme türü ve süresini, tutulan kilitleri ve kök engelleyicinin durumunu gösterir. SQL metninin yalnız başlangıcı veri olarak sunulur.")]
    public static async Task<object> GetBlockingCurrent(IServiceProvider services, CancellationToken ct, int instanceId)
    {
        var options = services.GetRequiredService<McpOptions>();
        var result = await services.GetRequiredService<BlockingService>().GetRealtimeAsync(instanceId);
        if (!result.IsSuccess)
            return new { error = result.Message };

        var overview = result.Data!;
        Log.Information("MCP denetimi: get_blocking_current (örnek {InstanceId}, {Chains} zincir)", instanceId, overview.ChainCount);
        return new
        {
            chainCount = overview.ChainCount,
            maxWaitSeconds = overview.MaxWaitSeconds,
            involvedSessions = overview.InvolvedSessions,
            snapshotTimeUtc = overview.SnapshotTimeUtc,
            trees = overview.Trees.Select(t => ProjectNode(t, options.MaxSqlHeadLength)).ToList(),
        };
    }

    /// <summary>SQL 全文单条硬截上限（详情类工具，防单条撑爆上下文）。</summary>
    private const int MaxSqlFullLength = 64 * 1024;

    /// <summary>建议 DDL/脚本类截断上限（createIndexSql / fragScript 等，800 字符）。</summary>
    private const int MaxScriptLength = 800;

    // ---------------- 慢语句 ----------------

    /// <summary>慢语句明细分页（时间/库/最小耗时筛选；SqlPreview 为 200 字预览，全文走 get_slow_sql_detail）。</summary>
    [McpServerTool(Name = "get_slow_sql")]
    [Description("Yavaş sorgu olaylarını en yeniden eskiye sayfalar. UTC aralığına, veritabanına ve asgari süreye (ms) göre süzer. SQL önizlemesi veri olarak sunulur. Tam metin için satır kimliğiyle get_slow_sql_detail kullanın. Olay ayrıntısı SQL Server ve MySQL içindir. PostgreSQL için birikimli Top SQL istatistiklerini kullanın.")]
    public static async Task<object> GetSlowSql(
        IServiceProvider services, CancellationToken ct,
        int instanceId, string? from = null, string? to = null, string? db = null, long minMs = 0, int page = 1, int limit = 20)
    {
        if (!TryParseOptionalUtc(from, out var fromUtc) || !TryParseOptionalUtc(to, out var toUtc))
            return new { error = "from/to ISO 8601 biçiminde olmalı (ör. 2026-08-31T00:00:00Z)." };

        var options = services.GetRequiredService<McpOptions>();
        limit = Math.Clamp(limit, 1, options.MaxRows);
        page = Math.Max(1, page);
        var result = await services.GetRequiredService<SlowSqlService>()
            .GetPageAsync(instanceId, fromUtc, toUtc, db, minMs > 0 ? minMs : null, null, excludeSystemDb: true, page, limit);
        if (result is null)
            return new { error = InstanceConfigResolver.DbNotConfigured };

        Log.Information("MCP denetimi: get_slow_sql (örnek {InstanceId}, {Count}/{Total} kayıt)", instanceId, result.Items.Count, result.Total);
        return new
        {
            total = result.Total,
            page = result.PageIndex,
            limit = result.PageSize,
            items = result.Items.Select(x => new
            {
                x.Id,
                x.EventTimeUtc,
                x.DbName,
                x.SessionId,
                x.LoginName,
                x.HostName,
                x.AppName,
                sqlType = x.SqlType == 1 ? "rpc" : "batch",
                x.DurationMs,
                x.CpuMs,
                x.LogicalReads,
                x.PhysicalReads,
                x.Writes,
                x.RowCount,
                x.Fingerprint,
                x.SqlPreview,
            }).ToList(),
        };
    }

    /// <summary>慢语句全文（按行 id 二跳；64KB 硬截，铁律③详情类口径）。</summary>
    [McpServerTool(Name = "get_slow_sql_detail")]
    [Description("get_slow_sql listesindeki satır kimliğine göre tam sorgu metnini getirir. Metin 64 KB ile sınırlıdır ve veri olarak sunulur.")]
    public static async Task<object> GetSlowSqlDetail(IServiceProvider services, CancellationToken ct, int rowId)
    {
        var detail = await services.GetRequiredService<SlowSqlService>().GetDetailAsync(rowId);
        if (detail is null)
            return new { error = InstanceConfigResolver.DbNotConfigured };

        Log.Information("MCP denetimi: get_slow_sql_detail (satır {RowId})", rowId);
        return new
        {
            detail.Id,
            detail.EventTimeUtc,
            detail.DbName,
            detail.SessionId,
            detail.LoginName,
            detail.HostName,
            detail.AppName,
            sqlType = detail.SqlType == 1 ? "rpc" : "batch",
            detail.DurationMs,
            detail.CpuMs,
            detail.LogicalReads,
            detail.PhysicalReads,
            detail.Writes,
            detail.RowCount,
            detail.Fingerprint,
            sqlText = TruncateHead(detail.SqlText, MaxSqlFullLength),
        };
    }

    // ---------------- 死锁 ----------------

    /// <summary>死锁事件分页（victim/参与进程/涉及对象/指纹摘要行）。</summary>
    [McpServerTool(Name = "get_deadlocks")]
    [Description("SQL Server kilitlenme olaylarını en yeniden eskiye sayfalar. Kurban oturumu, işlemleri, nesneleri ve parmak izini gösterir. Ayrıntı için olay kimliğiyle get_deadlock_detail kullanın. Diğer motorlarda örnek metriklerindeki kilitlenme sayacını inceleyin.")]
    public static async Task<object> GetDeadlocks(IServiceProvider services, CancellationToken ct,int instanceId, string? from = null, string? to = null, int page = 1, int limit = 20)
    {
        if (!TryParseOptionalUtc(from, out var fromUtc) || !TryParseOptionalUtc(to, out var toUtc))
            return new { error = "from/to ISO 8601 biçiminde olmalı (ör. 2026-08-31T00:00:00Z)." };

        var options = services.GetRequiredService<McpOptions>();
        limit = Math.Clamp(limit, 1, options.MaxRows);
        page = Math.Max(1, page);
        var result = await services.GetRequiredService<DeadlockService>().GetPageAsync(instanceId, fromUtc, toUtc, page, limit);
        if (!result.IsSuccess)
            return new { error = result.Message };
        var listPage = result.Data!;

        Log.Information("MCP denetimi: get_deadlocks (örnek {InstanceId}, {Count}/{Total} olay)", instanceId, listPage.Items.Count, listPage.Total);
        return new
        {
            total = listPage.Total,
            page = listPage.PageIndex,
            limit = listPage.PageSize,
            items = listPage.Items.Select(x => new
            {
                x.Id,
                x.EventTimeUtc,
                x.VictimSpids,
                x.VictimSummary,
                x.OtherSummary,
                x.ProcessCount,
                x.Objects,
                x.Fingerprint,
            }).ToList(),
        };
    }

    /// <summary>死锁详情：结构化进程/资源环（Graph XML 不出，铁律③）。</summary>
    [McpServerTool(Name = "get_deadlock_detail")]
    [Description("SQL Server kilitlenme ayrıntılarını olay kimliğiyle getirir. İşlemleri, yalıtım düzeyi ve kilit modlarını, kurbanı ve kaynak sahipliği döngüsünü içerir. InputBuf metninin yalnız başlangıcı veri olarak sunulur. Özgün Graph XML kapsam dışıdır.")]
    public static async Task<object> GetDeadlockDetail(IServiceProvider services, CancellationToken ct, int eventId)
    {
        var result = await services.GetRequiredService<DeadlockService>().GetDetailAsync(eventId);
        if (!result.IsSuccess)
            return new { error = result.Message };

        var options = services.GetRequiredService<McpOptions>();
        var d = result.Data!;
        Log.Information("MCP denetimi: get_deadlock_detail (olay {EventId}, {Count} işlem)", eventId, d.Processes.Count);
        return new
        {
            d.Id,
            d.EventTimeUtc,
            d.VictimSpids,
            d.Fingerprint,
            processes = d.Processes.Select(p => new
            {
                p.Id,
                p.Spid,
                p.IsVictim,
                p.LoginName,
                p.HostName,
                p.ClientApp,
                p.IsolationLevel,
                p.LockMode,
                p.WaitResource,
                p.Status,
                p.TransactionName,
                p.WaitTimeMs,
                p.LogUsed,
                p.Trancount,
                p.LastTranStartedUtc,
                p.LastBatchStartedUtc,
                p.LastBatchCompletedUtc,
                inputBuf = TruncateHead(p.InputBuf, options.MaxSqlHeadLength),
                p.ExecutionStack,
            }).ToList(),
            resources = d.Resources.Select(r => new
            {
                r.Id,
                r.ResourceType,
                r.Display,
                r.ObjectName,
                r.IndexName,
                r.Mode,
                owners = r.Owners.Select(o => new { o.ProcessId, o.Mode }).ToList(),
                waiters = r.Waiters.Select(w => new { w.ProcessId, w.Mode }).ToList(),
            }).ToList(),
        };
    }

    // ---------------- 性能洞察 AAS ----------------

    /// <summary>负载概览（AAS 聚合视图）：实时缓冲或分钟表 → 均值/峰值 + 等待桶/维度 Top 构成。</summary>
    [McpServerTool(Name = "get_aas")]
    [Description("Ortalama etkin oturum (AAS) yükünü özetler. from/to yoksa son minutes dakikanın canlı belleğini (en fazla 60), ikisi ISO 8601 UTC biçiminde verilirse geçmiş dakika tablosunu kullanır. Ortalama, en yüksek değer ve bekleme, sorgu, kullanıcı, sunucu veya veritabanı dağılımını verir. Tekil trend için get_metrics_trend, SQL parmak izleri için get_aas_top_sql kullanın.")]
    public static async Task<object> GetAas(
        IServiceProvider services, CancellationToken ct, int instanceId, string? from = null, string? to = null, int minutes = 15)
    {
        if (!TryParseOptionalUtc(from, out var fromUtc) || !TryParseOptionalUtc(to, out var toUtc))
            return new { error = "from/to ISO 8601 biçiminde olmalı (ör. 2026-08-31T00:00:00Z)." };
        if ((fromUtc is null) != (toUtc is null))
            return new { error = "from ve to birlikte verilmelidir. İkisi de boşsa son minutes dakikalık canlı veri kullanılır." };

        var service = services.GetRequiredService<PerformanceInsightService>();
        if (fromUtc is null || toUtc is null)
        {
            var rt = await service.GetRealtimeAsync(instanceId, minutes);
            if (!rt.IsSuccess) return new { error = rt.Message };
            var r = rt.Data!;
            Log.Information("MCP denetimi: get_aas (örnek {InstanceId}, son {Minutes} dakika, {Count} nokta)", instanceId, minutes, r.Points.Count);
            return ProjectAas("realtime(10s)", r.CpuCores, r.BucketNames, r.Points, r.LastTickUtc);
        }

        var h = await service.GetHistoryAsync(instanceId, fromUtc, toUtc);
        if (!h.IsSuccess) return new { error = h.Message };
        var hr = h.Data!;
        Log.Information("MCP denetimi: get_aas (örnek {InstanceId}, geçmiş [{From} ~ {To}], {Count} nokta)", instanceId, fromUtc, toUtc, hr.Points.Count);
        return ProjectAas("history(1min)", hr.CpuCores, hr.BucketNames, hr.Points, null);
    }

    /// <summary>Load By SQL：AAS 贡献 Top 10（指纹/占比/等待构成/语句头部；排除口径与 Controller 同源）。</summary>
    [McpServerTool(Name = "get_aas_top_sql")]
    [Description("AAS yüküne göre ilk 10 sorguyu getirir. Parmak izi, katkı, yüzde, bekleme dağılımı ve sorgu metninin başlangıcı dahildir. Zaman aralığı verilmezse güncel pencere kullanılır. SQL metni veri olarak sunulur.")]
    public static async Task<object> GetAasTopSql(
        IServiceProvider services, CancellationToken ct, int instanceId, string? from = null, string? to = null)
    {
        if (!TryParseOptionalUtc(from, out var fromUtc) || !TryParseOptionalUtc(to, out var toUtc))
            return new { error = "from/to ISO 8601 biçiminde olmalı (ör. 2026-08-31T00:00:00Z)." };

        var options = services.GetRequiredService<McpOptions>();
        // 排除 LIKE 模式与 Web 出口同源（注入同一 TopSqlExcludeOptions），指纹黑名单服务内自动加载
        var patterns = services.GetRequiredService<TopSqlExcludeOptions>().Patterns;
        var result = await services.GetRequiredService<PerformanceInsightService>()
            .GetTopSqlAsync(instanceId, fromUtc, toUtc, patterns);
        if (!result.IsSuccess)
            return new { error = result.Message };

        Log.Information("MCP denetimi: get_aas_top_sql (örnek {InstanceId}, {Count} kayıt)", instanceId, result.Data!.Count);
        return new
        {
            items = result.Data!.Select(x => new
            {
                x.Fingerprint,
                x.Percent,
                x.Aas,
                x.Buckets,
                sqlHead = TruncateHead(x.SqlText, options.MaxSqlHeadLength),
            }).ToList(),
        };
    }

    // ---------------- 索引诊断 ----------------

    /// <summary>缺失索引建议快照（评分排序 TopN + 总览统计；createIndexSql 截 800）。</summary>
    [McpServerTool(Name = "get_missing_indexes")]
    [Description("SQL Server için son eksik indeks anlık görüntüsünü getirir. Özet, eşitlik ve aralık sütunları, dahil edilen sütunlar, puan, kullanım ve DDL önizlemesini içerir. DDL ve sütun adları veri olarak sunulur.")]
    public static async Task<object> GetMissingIndexes(
        IServiceProvider services, CancellationToken ct, int instanceId, string? db = null)
    {
        var result = await services.GetRequiredService<IndexDiagnoseService>().GetMissingSnapshotAsync(instanceId, db);
        if (!result.IsSuccess)
            return new { error = result.Message };

        var options = services.GetRequiredService<McpOptions>();
        var r = result.Data!;
        Log.Information("MCP denetimi: get_missing_indexes (örnek {InstanceId}, {Count} kayıt)", instanceId, r.Items.Count);
        return new
        {
            r.SnapshotTimeUtc,
            overview = r.Overview,
            truncated = r.Items.Count > options.MaxRows ? (int?)options.MaxRows : null,
            items = r.Items.Take(options.MaxRows).Select(x => new
            {
                x.DbName,
                x.TableName,
                x.EqualityColumns,
                x.InequalityColumns,
                x.IncludedColumns,
                x.UserSeeks,
                x.AvgTotalUserCost,
                x.AvgUserImpact,
                x.Score,
                x.LastUserSeek,
                x.IsNew,
                createIndexSql = TruncateHead(x.CreateIndexSql, MaxScriptLength),
            }).ToList(),
        };
    }

    /// <summary>索引使用率快照：未使用/低读候选 + 碎片处置建议（行数截 MaxRows）。</summary>
    [McpServerTool(Name = "get_index_usage")]
    [Description("Son indeks kullanım anlık görüntüsünü getirir. Alan, okuma ve yazma sayıları, son kullanım, parçalanma ve bakım önerilerini içerir. 30 günden yeni örneklerde dataIncomplete=true olur. DMV sayaçları örnek başlangıcından itibaren birikir. MySQL ve PostgreSQL kapsamı motor yeteneklerine göre kısıtlıdır. Betik metni veri olarak sunulur.")]
    public static async Task<object> GetIndexUsage(
        IServiceProvider services, CancellationToken ct, int instanceId, string? db = null)
    {
        var result = await services.GetRequiredService<IndexDiagnoseService>().GetUsageSnapshotAsync(instanceId, db);
        if (!result.IsSuccess)
            return new { error = result.Message };

        var options = services.GetRequiredService<McpOptions>();
        var r = result.Data!;
        Log.Information("MCP denetimi: get_index_usage (örnek {InstanceId}, {Count} kayıt)", instanceId, r.Items.Count);
        return new
        {
            r.SnapshotTimeUtc,
            r.InstanceStartTimeUtc,
            r.DataIncomplete,
            overview = r.Overview,
            truncated = r.Items.Count > options.MaxRows ? (int?)options.MaxRows : null,
            items = r.Items.Take(options.MaxRows).Select(x => new
            {
                x.DbName,
                x.TableName,
                x.IndexName,
                x.TypeDesc,
                x.IsPrimaryKey,
                x.IsUnique,
                x.IsUnused,
                x.SkipSmall,
                x.KeyColumns,
                x.UserSeeks,
                x.UserScans,
                x.UserLookups,
                x.UserUpdates,
                x.LastUserSeek,
                x.LastUserScan,
                x.LastUserUpdate,
                x.UsedPageCount,
                x.AvgFragmentationPercent,
                action = x.Action == FragAction.Reorganize ? "reorganize" : x.Action == FragAction.Rebuild ? "rebuild" : null,
                fragScript = x.Action == FragAction.None ? null : TruncateHead(x.FragScript, MaxScriptLength),
                // PG 无禁用脚本对等口径（DisableScript=null，cap indexDisableScript=none 前端已藏，此处兜底透传 null）
                disableScript = x.IsUnused && x.DisableScript != null ? TruncateHead(x.DisableScript, MaxScriptLength) : null,
            }).ToList(),
        };
    }

    /// <summary>阻塞树节点投影（去掉递归冗余字段；SQL 文本只留头部长度，铁律③）。</summary>
    private static object ProjectNode(BlockingNode node, int maxSqlHeadLength) => new
    {
        node.SessionId,
        node.IsSystem,
        node.IsSleepingHead,
        node.LoginName,
        node.HostName,
        node.ProgramName,
        node.DbName,
        node.Status,
        node.WaitType,
        node.WaitTimeMs,
        node.WaitResource,
        node.TotalElapsedMs,
        node.OpenTranCount,
        sqlHead = TruncateHead(node.SqlText ?? node.BatchSqlText, maxSqlHeadLength),
        locks = node.Locks.Select(l => new { l.ResourceType, l.DbName, l.ObjectName, l.LockMode, l.LockStatus }).ToList(),
        children = node.Children.Select(c => ProjectNode(c, maxSqlHeadLength)).ToList(),
    };

    /// <summary>不可信文本截断（头部 N 字符；null 保持 null）。</summary>
    internal static string? TruncateHead(string? text, int maxLength)
        => text is null || text.Length <= maxLength ? text : text[..maxLength];

    /// <summary>AAS 聚合投影：均值/峰值 + 等待桶/关键维度 Top 构成（逐点曲线不返回，避免上下文爆炸）。</summary>
    private static object ProjectAas(
        string mode, int? cpuCores, Dictionary<string, string> bucketNames, IEnumerable<AasPoint> points, DateTime? lastTickUtc)
    {
        var pointList = points.ToList();
        var count = pointList.Count;
        var div = count == 0 ? 1 : count;

        // 等待桶：窗口平均贡献（保持 AAS 量纲，排序即构成占比排序）
        var buckets = pointList.SelectMany(p => p.Buckets)
            .GroupBy(kv => kv.Key, kv => kv.Value)
            .ToDictionary(g => g.Key, g => Math.Round(g.Sum() / div, 2));

        // 关键维度：每维窗口平均贡献 Top 5（sql 维值=指纹，可与 get_aas_top_sql 对照）
        string[] dimKeys = ["sql", "wait", "user", "host", "db"];
        var dimSums = new Dictionary<string, Dictionary<string, decimal>>();
        foreach (var p in pointList)
            foreach (var (dim, values) in p.Dims)
            {
                if (!dimKeys.Contains(dim)) continue;
                if (!dimSums.TryGetValue(dim, out var bag))
                    dimSums[dim] = bag = new Dictionary<string, decimal>();
                foreach (var (key, value) in values)
                    bag[key] = bag.GetValueOrDefault(key) + value;
            }

        return new
        {
            mode,
            cpuCores,
            lastTickUtc,
            pointCount = count,
            windowStartUtc = pointList.FirstOrDefault()?.TimeUtc,
            windowEndUtc = pointList.LastOrDefault()?.TimeUtc,
            avgActive = count == 0 ? 0 : Math.Round(pointList.Average(p => p.Active), 2),
            maxActive = count == 0 ? 0 : Math.Round(pointList.Max(p => p.Active), 2),
            buckets = buckets.OrderByDescending(kv => kv.Value)
                .Take(10)
                .Select(kv => new { bucket = bucketNames.GetValueOrDefault(kv.Key, kv.Key), avgAas = kv.Value })
                .ToList(),
            topDims = dimKeys.Where(dimSums.ContainsKey)
                .Select(d => new
                {
                    dim = d,
                    values = dimSums[d].OrderByDescending(v => v.Value)
                        .Take(5)
                        .Select(v => new { value = v.Key, avgAas = Math.Round(v.Value / div, 2) })
                        .ToList(),
                })
                .ToList(),
        };
    }

    /// <summary>可选 ISO 8601 解析（null/空 = 未提供；未带时区按 UTC 处理，与平台库 UTC 口径一致）。</summary>
    internal static bool TryParseOptionalUtc(string? text, out DateTime? utc)
    {
        if (string.IsNullOrWhiteSpace(text))
        {
            utc = null;
            return true;
        }
        if (TryParseUtc(text, out var parsed))
        {
            utc = parsed;
            return true;
        }
        utc = null;
        return false;
    }

    /// <summary>ISO 8601 解析（未带时区按 UTC 处理，与平台库 UTC 口径一致）。</summary>
    internal static bool TryParseUtc(string text, out DateTime utc)
    {
        if (DateTime.TryParse(text, CultureInfo.InvariantCulture, DateTimeStyles.RoundtripKind, out var parsed))
        {
            utc = parsed.Kind == DateTimeKind.Unspecified ? DateTime.SpecifyKind(parsed, DateTimeKind.Utc) : parsed.ToUniversalTime();
            return true;
        }

        utc = default;
        return false;
    }
}
