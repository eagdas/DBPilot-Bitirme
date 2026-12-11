using System.Data;
using System.Diagnostics;
using System.Reflection;
using System.Text.Json;
using System.Text.RegularExpressions;
using Microsoft.Data.SqlClient;

const string Target = "DBPilot_5B_AutoClose_Lab";
const string Server = @"lpc:.\DBPILOTLAB";
var json = new JsonSerializerOptions(JsonSerializerDefaults.Web);

void Signal(string phase, object data) => Console.WriteLine(JsonSerializer.Serialize(new { phase, data }, json));

if (args is ["--self-check"])
{
    var version = typeof(SqlConnection).Assembly.GetName().Version;
    Signal("self-check", new { version = version?.ToString() });
    return 0;
}

if (args.Length != 1)
    return 2;

var input = Path.GetFullPath(args[0]);
var request = JsonSerializer.Deserialize<MeasureRequest>(File.ReadAllText(input), json);
if (request is null || !Regex.IsMatch(request.Token, "^[0-9a-f]{32}$") ||
    !Regex.IsMatch(request.Label, "^[A-Za-z0-9]{1,32}$") || request.Calls is < 1 or > 1200 ||
    request.Warmup is < 0 or > 48 || request.DeadlineUtc.Offset != TimeSpan.Zero ||
    request.DeadlineUtc <= DateTimeOffset.UtcNow || request.DeadlineUtc > DateTimeOffset.UtcNow.AddMinutes(2))
{
    Console.Error.WriteLine("Invalid diagnostic request.");
    return 2;
}

var marker = $"DBPilotAutoClose/v1/DBPILOTLAB/{request.Owner:D}/{Target}";
var options = new SqlConnectionStringBuilder
{
    DataSource = Server, InitialCatalog = Target, IntegratedSecurity = true, Encrypt = SqlConnectionEncryptOption.Optional,
    TrustServerCertificate = true, ConnectTimeout = 8, ConnectRetryCount = 0, Pooling = false,
    MultipleActiveResultSets = false, PacketSize = 4096, ApplicationName = "DBPilot-Paired-CSharp",
};
var sql = Regex.Replace(Resource("siparis_okuma.sql").Trim(), "\\s+", " ");
sql = "SELECT /* DBPilotXE " + request.Token + " " + request.Label + " */ " + sql["SELECT ".Length..];
var samples = new CallSample[request.Calls];
var completed = 0;
string? failure = null;
double openMs = 0, setupMs = 0, warmupMs = 0, waitMs = 0, measurementMs = 0, closeMs = 0;
long measurementStart = 0, measurementEnd = 0;
Dictionary<string, object>? identity = null;
var connection = new SqlConnection(options.ConnectionString);
try
{
    var start = Stopwatch.GetTimestamp();
    connection.Open();
    openMs = Stopwatch.GetElapsedTime(start).TotalMilliseconds;

    start = Stopwatch.GetTimestamp();
    using (var settings = new SqlCommand(Resource("session.sql"), connection) { CommandTimeout = 20 })
        settings.ExecuteNonQuery();
    identity = Identity(connection);
    if (!string.Equals((string)identity["Machine"], Environment.MachineName, StringComparison.OrdinalIgnoreCase) ||
        (string)identity["Instance"] != "DBPILOTLAB" || (int)identity["MajorVersion"] != 16 ||
        !((string)identity["Edition"]).StartsWith("Express Edition", StringComparison.Ordinal) ||
        (string)identity["Target"] != Target || (string)identity["Transport"] != "Shared memory" ||
        (bool)identity["AutoClose"] || (string)identity["OwnerMarker"] != marker ||
        Convert.ToInt32(identity["IsolationLevel"]) != 2 || (int)identity["LockTimeoutMs"] != 5000 ||
        (int)identity["OpenTransactions"] != 0 || (int)identity["PacketSize"] != 4096)
        throw new InvalidOperationException("The connection does not match the owned diagnostic twin.");
    identity.Remove("OwnerMarker");
    using var cmd = new SqlCommand(Resource("measure.sql"), connection) { CommandTimeout = 20 };
    cmd.Parameters.Add("@pTarget", SqlDbType.NVarChar, 128).Value = Target;
    cmd.Parameters.Add("@pDeadline", SqlDbType.DateTime2).Value = request.DeadlineUtc.UtcDateTime;
    cmd.Parameters.Add("@pOwner", SqlDbType.NVarChar, 256).Value = marker;
    cmd.Parameters.Add("@pStmt", SqlDbType.NVarChar, -1).Value = sql;
    cmd.Parameters.Add("@pCustomer", SqlDbType.Int).Value = 1372;
    cmd.Parameters.Add("@pFrom", SqlDbType.Date).Value = new DateTime(2024, 1, 1);
    cmd.Parameters.Add("@pTo", SqlDbType.Date).Value = new DateTime(2025, 1, 1);
    cmd.Parameters.Add("@pRegion", SqlDbType.Char, 2).Value = "NL";
    setupMs = Stopwatch.GetElapsedTime(start).TotalMilliseconds;

    start = Stopwatch.GetTimestamp();
    for (var i = 0; i < request.Warmup; i++)
        Call(cmd, request.DeadlineUtc, detailed: false);
    warmupMs = Stopwatch.GetElapsedTime(start).TotalMilliseconds;
    start = Stopwatch.GetTimestamp();
    Signal("ready", new { openMs, setupMs, warmupMs, identity });
    if (Console.ReadLine() != "GO")
        throw new InvalidOperationException("Measurement was not started by the supervisor.");
    waitMs = Stopwatch.GetElapsedTime(start).TotalMilliseconds;

    measurementStart = Stopwatch.GetTimestamp();
    for (; completed < samples.Length; completed++)
        samples[completed] = Call(cmd, request.DeadlineUtc, request.Detailed);
    measurementEnd = Stopwatch.GetTimestamp();
    measurementMs = Stopwatch.GetElapsedTime(measurementStart, measurementEnd).TotalMilliseconds;
    Signal("measured", new { completed, measurementMs });
}
catch (Exception error)
{
    failure = error.Message;
    if (measurementStart != 0 && measurementEnd == 0)
    {
        measurementEnd = Stopwatch.GetTimestamp();
        measurementMs = Stopwatch.GetElapsedTime(measurementStart, measurementEnd).TotalMilliseconds;
    }
}
finally
{
    var start = Stopwatch.GetTimestamp();
    connection.Dispose();
    closeMs = Stopwatch.GetElapsedTime(start).TotalMilliseconds;
}

var writeStart = Stopwatch.GetTimestamp();
using (var stream = new FileStream(Path.Combine(Path.GetDirectoryName(input)!, "worker-result.json"), FileMode.CreateNew))
    JsonSerializer.Serialize(stream, new { completed, failure, openMs, setupMs, warmupMs, waitMs, measurementMs,
        measurementStart, measurementEnd, closeMs, identity, samples = samples[..completed] }, json);
var fileWriteMs = Stopwatch.GetElapsedTime(writeStart).TotalMilliseconds;
Signal("done", new { completed, failure, closeMs, fileWriteMs });
return failure is null ? 0 : 1;

static CallSample Call(SqlCommand command, DateTimeOffset deadline, bool detailed)
{
    if (DateTimeOffset.UtcNow >= deadline)
        throw new TimeoutException("The diagnostic arm deadline expired.");
    var start = Stopwatch.GetTimestamp();
    using var reader = command.ExecuteReader();
    var executed = detailed ? Stopwatch.GetTimestamp() : 0;
    long count = 0, checksum = 0;
    var rows = 0;
    do
    {
        while (reader.Read())
        {
            if (reader.FieldCount != 2)
                throw new InvalidOperationException("The diagnostic statement returned an unexpected shape.");
            rows++;
            count = reader.GetInt64(0);
            checksum = reader.GetInt64(1);
        }
    } while (reader.NextResult());
    var end = Stopwatch.GetTimestamp();
    if (rows != 1 || count != 14 || checksum != 21)
        throw new InvalidOperationException("The diagnostic statement returned an unexpected result.");
    return new(Stopwatch.GetElapsedTime(start, end).TotalMilliseconds,
        detailed ? Stopwatch.GetElapsedTime(start, executed).TotalMilliseconds : null,
        detailed ? Stopwatch.GetElapsedTime(executed, end).TotalMilliseconds : null);
}

static Dictionary<string, object> Identity(SqlConnection connection)
{
    using var command = new SqlCommand(Resource("identity.sql"), connection) { CommandTimeout = 20 };
    using var reader = command.ExecuteReader();
    if (!reader.Read())
        throw new InvalidOperationException("The diagnostic ownership is missing.");
    var values = Enumerable.Range(0, reader.FieldCount).ToDictionary(reader.GetName, reader.GetValue);
    if (reader.Read())
        throw new InvalidOperationException("The diagnostic ownership is ambiguous.");
    return values;
}

static string Resource(string name)
{
    using var stream = Assembly.GetExecutingAssembly().GetManifestResourceStream(name)
        ?? throw new InvalidOperationException($"Missing embedded SQL resource: {name}");
    using var reader = new StreamReader(stream);
    return reader.ReadToEnd();
}

internal record MeasureRequest(Guid Owner, string Token, string Label, DateTimeOffset DeadlineUtc, int Warmup, int Calls, bool Detailed);
internal record CallSample(double ClientMs, double? ExecuteMs, double? FetchMs);
