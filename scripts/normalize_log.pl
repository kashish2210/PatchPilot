#!/usr/bin/env perl
use strict;
use warnings;
use POSIX qw(strftime);

my ($logfile, $ci_type) = @ARGV;
$ci_type //= "auto";

open(my $fh, '<', $logfile) or die "Cannot open: $!";
my @lines = <$fh>;
close($fh);

for my $line (@lines) {
    chomp $line;
    
    if ($ci_type eq "github" || $line =~ /^##\[/) {
        $line =~ s/^##\[(\w+)\]/[$1]/;
        $line =~ s/^\d{4}-\d{2}-\d{2}T[\d:]+Z\s+//;
    }
    elsif ($ci_type eq "jenkins" || $line =~ /^\d{2}:\d{2}:\d{2}\s+\[/) {
        $line =~ s/^\d{2}:\d{2}:\d{2}\s+//;
        $line =~ s/\[INFO\]\s+//g;
    }
    elsif ($ci_type eq "circleci" || $line =~ /^\[\d{2}:\d{2}:\d{2}\]/) {
        $line =~ s/^\[\d{2}:\d{2}:\d{2}\]\s+//;
        $line =~ s/^={3,}>>\s+//;
    }
    
    print "$line\n" if $line !~ /^\s*$/;
}
