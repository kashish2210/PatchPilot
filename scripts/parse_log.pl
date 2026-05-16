#!/usr/bin/env perl
use strict;
use warnings;
use JSON;

my $logfile = $ARGV[0] or die "Usage: $0 <logfile>\n";
open(my $fh, '<', $logfile) or die "Cannot open: $!";
my @lines = <$fh>;
close($fh);
chomp @lines;

my %result = (
    error_type    => "Unknown",
    error_message => "No error found",
    stack_trace   => [],
    failing_step  => "",
    exit_code     => undef,
    line_number   => undef,
);

my %patterns = (
    python_exception => qr/(?<type>[A-Z]\w+(?:Error|Exception|Warning)):\s+(?<msg>.+)/,
    node_error       => qr/(?<type>Error):\s+(?<msg>Cannot find module .+)/,
    maven_error      => qr/\[(?<type>ERROR)\]\s+(?<msg>BUILD FAILURE.*)/,
    gradle_error     => qr/(?<type>FAILURE):\s+(?<msg>Build failed with an exception)/,
    go_error         => qr/(?<type>FAIL)\s+(?<msg>\S+)\s+\[build failed\]/,
    exit_code        => qr/Process completed with exit code (?<code>\d+)/,
    github_step      => qr/^##\[error\](?<msg>.+)/,
    npm_error        => qr/npm (?<type>ERR!)\s+(?<msg>.+)/,
    junit_fail       => qr/Tests run: \d+, Failures: (?<fails>\d+), Errors: (?<errs>\d+)/,
);

my @stack_lines;
my $in_stack = 0;
my $error_found = 0;

for my $i (0 .. $#lines) {
    my $line = $lines[$i];

    if ($line =~ /^##\[group\]Run (.+)/) {
        $result{failing_step} = $1;
    }

    if (!$error_found && $line =~ $patterns{exit_code}) {
        $result{exit_code} = $+{code};
    }

    for my $type (keys %patterns) {
        next if $type eq 'exit_code';
        
        if (!$error_found && $line =~ $patterns{$type}) {
            $result{error_type}    = $+{type} // $type;
            $result{error_message} = $+{msg}  // $line;
            $result{line_number}   = $i + 1;
            $error_found = 1;
            $in_stack = 1;
            last;
        }
    }

    if ($in_stack && $error_found) {
        if ($line =~ /^\s+(at |File "|in )/ || $line =~ /Traceback/) {
            push @stack_lines, $line;
        } elsif (@stack_lines > 15) {
            $in_stack = 0;
        }
    }
}

$result{stack_trace} = \@stack_lines;
$result{category} = classify($result{error_type}, $result{error_message});

print encode_json(\%result) . "\n";

sub classify {
    my ($type, $msg) = @_;
    return "dependency"  if $msg =~ /No module named|Cannot find module|not found in PATH/i;
    return "syntax"      if $type =~ /SyntaxError|ParseError/;
    return "test"        if $type =~ /AssertionError|FAILED|junit/i;
    return "build"       if $msg  =~ /BUILD FAILURE|compilation error/i;
    return "config"      if $msg  =~ /\.ya?ml|\.json|\.toml|config/i;
    return "permission"  if $msg  =~ /Permission denied|EACCES/i;
    return "network"     if $msg  =~ /ECONNREFUSED|timeout|unreachable/i;
    return "unknown";
}
