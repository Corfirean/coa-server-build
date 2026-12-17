# Adds a second page file on a GitHub-hosted runner, without a reboot.
# Linking worldserver.exe needs more memory than the 16 GB runner and its default
# page file offer, and link.exe then stops with LNK1102 (out of memory).
param(
    [ValidateRange(1, 64)][int]$SizeGB = 16,
    [ValidateRange(1, 64)][int]$KeepFreeGB = 20
)
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted') {
    throw 'This script changes system paging and only runs on GitHub-hosted runners.'
}

function Show-Memory([string]$Label) {
    $os = Get-CimInstance Win32_OperatingSystem
    Write-Host ("{0}: RAM {1:N1} GB, commit limit {2:N1} GB, free commit {3:N1} GB" -f $Label,
        ($os.TotalVisibleMemorySize / 1MB), ($os.TotalVirtualMemorySize / 1MB), ($os.FreeVirtualMemory / 1MB))
    return $os.TotalVirtualMemorySize / 1MB
}

Get-CimInstance Win32_PageFileUsage | ForEach-Object { Write-Host "Page file: $($_.Name) $($_.AllocatedBaseSize) MB" }
$drives = Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3' | Sort-Object FreeSpace -Descending
$drives | ForEach-Object { Write-Host ("Drive {0} {1:N1} GB free" -f $_.DeviceID, ($_.FreeSpace / 1GB)) }
$before = Show-Memory 'Before'
$drive = $drives | Select-Object -First 1
if ($drive.FreeSpace / 1GB -lt $SizeGB + $KeepFreeGB) {
    throw "Drive $($drive.DeviceID) has too little free space for a $SizeGB GB page file."
}

Add-Type -TypeDefinition @'
using System;
using System.ComponentModel;
using System.Runtime.InteropServices;
public static class PageFile
{
    [StructLayout(LayoutKind.Sequential)]
    struct UnicodeString { public ushort Length; public ushort MaximumLength; public IntPtr Buffer; }
    [StructLayout(LayoutKind.Sequential, Pack = 4)]
    struct TokenPrivileges { public uint Count; public long Luid; public uint Attributes; }

    [DllImport("ntdll.dll")]
    static extern int NtCreatePagingFile(ref UnicodeString name, ref long minimum, ref long maximum, uint reserved);
    [DllImport("ntdll.dll")]
    static extern int RtlNtStatusToDosError(int status);
    [DllImport("kernel32.dll")]
    static extern IntPtr GetCurrentProcess();
    [DllImport("kernel32.dll")]
    static extern bool CloseHandle(IntPtr handle);
    [DllImport("advapi32.dll", SetLastError = true)]
    static extern bool OpenProcessToken(IntPtr process, uint access, out IntPtr token);
    [DllImport("advapi32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    static extern bool LookupPrivilegeValueW(string system, string name, out long luid);
    [DllImport("advapi32.dll", SetLastError = true)]
    static extern bool AdjustTokenPrivileges(IntPtr token, bool disableAll, ref TokenPrivileges state, uint length, IntPtr previous, IntPtr returned);

    public static void Create(string ntPath, long bytes)
    {
        IntPtr token;
        if (!OpenProcessToken(GetCurrentProcess(), 0x28, out token)) throw new Win32Exception();
        try
        {
            var state = new TokenPrivileges { Count = 1, Attributes = 2 };
            if (!LookupPrivilegeValueW(null, "SeCreatePagefilePrivilege", out state.Luid)) throw new Win32Exception();
            bool adjusted = AdjustTokenPrivileges(token, false, ref state, 0, IntPtr.Zero, IntPtr.Zero);
            int error = Marshal.GetLastWin32Error();
            if (!adjusted || error != 0) throw new Win32Exception(error);
        }
        finally { CloseHandle(token); }

        IntPtr buffer = Marshal.StringToHGlobalUni(ntPath);
        try
        {
            var name = new UnicodeString { Length = (ushort)(ntPath.Length * 2), MaximumLength = (ushort)(ntPath.Length * 2 + 2), Buffer = buffer };
            long minimum = bytes, maximum = bytes;
            int status = NtCreatePagingFile(ref name, ref minimum, ref maximum, 0);
            if (status < 0) throw new Win32Exception(RtlNtStatusToDosError(status), "NtCreatePagingFile failed with 0x" + status.ToString("X8"));
        }
        finally { Marshal.FreeHGlobal(buffer); }
    }
}
'@
[PageFile]::Create("\??\$($drive.DeviceID)\coa-link-pagefile.sys", [long]$SizeGB * 1GB)

$after = Show-Memory 'After'
if ($after - $before -lt $SizeGB * 0.9) { throw "The commit limit did not grow by $SizeGB GB." }
