namespace DBPilot.Core.Instances;

/// <summary>
/// 采集账号所需的服务器级权限清单：缺失项逐条给出影响与修复脚本。
/// </summary>
public static class PermissionCatalog
{
    public class Required
    {
        public required string Permission { get; init; }
        public required string Impact { get; init; }
        public required string FixScript { get; init; }
    }

    /// <summary>慢 SQL XE 通道依赖 ALTER ANY EVENT SESSION；Kill 会话可选权限不在此列。</summary>
    public static readonly IReadOnlyList<Required> All =
    [
        new()
        {
            Permission = "VIEW SERVER STATE",
            Impact = "DMV verileri okunamıyor. Performans analizi, Top SQL, indeks, engelleme ve kilitlenme teşhisi etkilenir.",
            FixScript = "GRANT VIEW SERVER STATE TO <kullanıcı_adı>;"
        },
        new()
        {
            Permission = "VIEW ANY DATABASE",
            Impact = "Veritabanları arasında metadata okunamıyor. Veritabanı listesi ve indeks filtreleri etkilenir.",
            FixScript = "GRANT VIEW ANY DATABASE TO <kullanıcı_adı>;"
        },
        new()
        {
            // The provider checks permissions at SERVER scope. VIEW DEFINITION is
            // a database-level permission; its server-level equivalent is VIEW ANY DEFINITION.
            Permission = "VIEW ANY DEFINITION",
            Impact = "İndeks ve dış anahtar metadata verileri okunamıyor. Eksik veya kullanılmayan indeks denetimi etkilenir.",
            FixScript = "USE [master]; GRANT VIEW ANY DEFINITION TO <kullanıcı_adı>;"
        },
        new()
        {
            Permission = "ALTER ANY EVENT SESSION",
            Impact = "Yavaş sorgu yakalama için XE oturumu oluşturulamıyor veya başlatılamıyor.",
            FixScript = "GRANT ALTER ANY EVENT SESSION TO <kullanıcı_adı>;"
        }
    ];

    /// <summary>对照实例返回的有效权限集，输出缺失项（含影响与修复脚本）。</summary>
    public static List<MissingPermission> FindMissing(IEnumerable<string> grantedPermissions)
    {
        var granted = new HashSet<string>(grantedPermissions, StringComparer.OrdinalIgnoreCase);
        return [.. All
            .Where(r => !granted.Contains(r.Permission))
            .Select(r => new MissingPermission
            {
                Permission = r.Permission,
                Impact = r.Impact,
                FixScript = r.FixScript
            })];
    }
}
