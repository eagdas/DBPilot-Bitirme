using System.ComponentModel;
using DBPilot.Common;

namespace DBPilot.UnitTests.CommonTests;

public class MiscExtensionTests
{
    private enum Status
    {
        [Description("启用")]
        Enabled,
        Disabled
    }

    [Fact]
    public void GetDescription_有特性返回描述_无特性返回枚举名()
    {
        Assert.Equal("启用", Status.Enabled.GetDescription());
        Assert.Equal("Disabled", Status.Disabled.GetDescription());
    }

    [Fact]
    public void GetDeepestException_取最内层()
    {
        var deepest = new ArgumentException("inner");
        Exception ex = new Exception("outer", new InvalidOperationException("middle", deepest));

        Assert.Same(deepest, ex.GetDeepestException());
    }

    [Fact]
    public void Enumerable与Object扩展()
    {
        List<int>? nullList = null;
        Assert.True(nullList.IsNullOrEmpty());
        Assert.True(new List<int>().IsNullOrEmpty());
        Assert.False(new[] { 1 }.IsNullOrEmpty());
        Assert.True(new[] { 1 }.IsNotNullOrEmpty());

        object? nullObj = null;
        Assert.True(nullObj.IsNull());
        Assert.False(new object().IsNull());
        Assert.Equal("", nullObj.ToStr());
        Assert.Equal("123", 123.ToStr());
    }

    [Theory]
    [InlineData(-1, "İzlenen örneğe bağlanılamadı.")]
    [InlineData(2, "İzlenen örneğe bağlanılamadı.")]
    [InlineData(53, "İzlenen örneğe bağlanılamadı.")]
    [InlineData(10060, "İzlenen örneğe bağlanılamadı.")]
    [InlineData(11001, "İzlenen örneğe bağlanılamadı.")]
    [InlineData(-2, "Sorgu zaman aşımına uğradı. Daha sonra tekrar deneyin.")]
    [InlineData(229, "Yetersiz izin. İzleme hesabının izinlerini kontrol edin.")]
    [InlineData(230, "Yetersiz izin. İzleme hesabının izinlerini kontrol edin.")]
    [InlineData(262, "Yetersiz izin. İzleme hesabının izinlerini kontrol edin.")]
    [InlineData(300, "Yetersiz izin. İzleme hesabının izinlerini kontrol edin.")]
    [InlineData(1205, "Sorguda kilitlenme veya kilit çakışması oldu. Tekrar deneyin.")]
    [InlineData(500, "Veritabanı sorgusu başarısız oldu.")]
    [InlineData(null, "Sunucu işlemi tamamlayamadı.")]
    public void FriendlyMessage_错误号分类(int? number, string expected)
    {
        Assert.Equal(expected, ExceptionExtension.Classify(number));
    }

    [Fact]
    public void FriendlyMessage_非Sql异常归服务器内部错误()
    {
        Exception ex = new Exception("outer", new InvalidOperationException("SELECT secret FROM x"));

        Assert.Equal("Sunucu işlemi tamamlayamadı.", ex.FriendlyMessage());
    }
}
