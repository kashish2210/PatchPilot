#!/usr/bin/env perl
use strict;
use warnings;

my $logfile = $ARGV[0] or die "Usage: $0 <logfile>\n";
my $CONTEXT_LINES = 10;

open(my $fh, '<', $logfile) or die "Cannot open $logfile: $!";
my @lines = <$fh>;
close($fh);
chomp @lines;

my @error_patterns = (
    qr/\w+Error:\s+.+/,
    qr/\w+Exception:\s+.+/,
    qr/FAILED\s+/,
    qr/ERROR:\s+/,
    qr/fatal:\s+/i,
    qr/Build FAILED/i,
    qr/Process completed with exit code [^0]/,
    qr/npm ERR!/,
    qr/COMPILATION ERROR/,
    qr/SyntaxError/,
    qr/AssertionError/,
);

my @skip_patterns = (
    qr/^##\[group\]/,
    qr/^##\[endgroup\]/,
    qr/^Add-in loading:/i,
    qr/^\s*$/,
    qr/Setting up .+ \.\.\./,
    qr/^Downloading /,
    qr/^Installing /,
    qr/^Unpacking /,
);

my @error_indices;

for my $i (0 .. $#lines) {
    my $line = $lines[$i];
    
    next if grep { $line =~ $_ } @skip_patterns;
    
    if (grep { $line =~ $_ } @error_patterns) {
        push @error_indices, $i;
    }
}

if (!@error_indices) {
    my $start = $#lines > 50 ? $#lines - 50 : 0;
    print join("\n", @lines[$start .. $#lines]);
    exit 0;
}

my %keep;
for my $idx (@error_indices) {
    my $start = $idx - $CONTEXT_LINES > 0 ? $idx - $CONTEXT_LINES : 0;
    my $end   = $idx + $CONTEXT_LINES < $#lines ? $idx + $CONTEXT_LINES : $#lines;
    $keep{$_} = 1 for ($start .. $end);
}

for my $i (sort { $a <=> $b } keys %keep) {
    print $lines[$i] . "\n";
}
